/** The application being entered. It lives in React state only and is never written anywhere. */
import type {
  ExpenseType,
  Frequency,
  IncomeFrequency,
  IncomeType,
  IntakeCitizenship,
  PersonRef,
  ResourceType,
} from '../lib/snapApplications';
import type { MedicaidKind, OneRelationshipKind } from '../lib/oneApplication';
import { unsigned, type SignedDraft } from '../lib/signedForms';
import type { RepresentativeBasis, RepresentativeProgram } from '../lib/representatives';

/** The SNAP application, or one application for several programs (#42). */
export type FormKind = 'snap' | 'one';

export const STEPS = [
  'people',
  'programs',
  'relationships',
  'living',
  'income',
  'expenses',
  'resources',
  'care',
  'transfers',
  'costs',
  'household',
  'about',
  'representatives',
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
    citizenship_status: IntakeCitizenship | '';
    disabled: YesNo;
  };
  relationships: { id: string; kind: OneRelationshipKind | ''; a: PersonRef; b: PersonRef };
  income: {
    id: string;
    person: PersonRef;
    type: IncomeType | '';
    amount: string;
    frequency: IncomeFrequency | '';
    /** Asked only for hourly pay. What was typed stays here, unsent, if that changes. */
    hours_per_week: string;
    /** Asked only for a foster care or guardianship payment: whom it is for. */
    for_person: PersonRef;
    /** Of self-employment, in the application for several programs only. */
    business_expenses: string;
  };
  expenses: {
    id: string;
    type: ExpenseType | '';
    amount: string;
    frequency: Frequency | '';
    paid_by: PersonRef;
  };
  resources: {
    id: string;
    type: ResourceType | '';
    value: string;
    owner: PersonRef;
    /** What it is used for, and whether a vehicle is licensed (#183). '' leaves it open. */
    use: string;
    licensed: YesNo;
    /** A second owner, and what is owed on it: the application for several programs only. */
    owner2: PersonRef;
    owed: string;
  };
  /** Something someone who asks for long-term care, or their spouse at home, gave away or sold
   * for less than it was worth (#42), and who received it, if that means no penalty. */
  transfers: {
    id: string;
    by: PersonRef;
    transferred_on: string;
    equity_value: string;
    received: string;
    returned: string;
    exemption: string;
  };
  /** What one of them pays a month: for a home, health insurance or a guardian. */
  costs: { id: string; person: PersonRef; type: string; amount: string };
  /** Someone who acts for a person, or for the SNAP household (#42). Checked boxes are "yes";
   * a box that doesn't go with the program chosen is not sent. */
  representatives: {
    id: string;
    person: PersonRef;
    program: RepresentativeProgram | '';
    name: string;
    organization: string;
    basis: RepresentativeBasis | '';
    signed_on: string;
    line1: string;
    city: string;
    state: string;
    zip5: string;
    sign_application: Checked;
    renewals: Checked;
    notices: Checked;
    all_matters: Checked;
    provider_or_staff: Checked;
    confidentiality_affirmed: Checked;
    for_application: Checked;
    for_benefits: Checked;
    agency_employee_or_retailer: Checked;
    written_approval: Checked;
    disqualified_for_fraud: Checked;
  };
}
export type RowSection = keyof Rows;
export type Checked = '' | 'yes';

/** Who lives (or eats) together: everyone, or groups numbered from "1", by person. */
export interface Grouping {
  everyone: YesNo;
  groups: Record<PersonRef, string>;
}
export const GROUPINGS = ['living_together', 'purchase_and_prepare_together'] as const;
export type GroupingName = (typeof GROUPINGS)[number];

/** Answers to the questions of `questions.ts`, by name. One that is no longer asked is not sent. */
export type Answers = Record<string, string>;

/** What is applied for: SNAP by the household, and Medicaid by each person. */
export interface Programs {
  snap: YesNo;
  people: Record<PersonRef, MedicaidKind[]>;
  /** Who is pregnant, as far as anyone says. Nobody here never counts as a "no". */
  pregnant: PersonRef[];
}

type RowLists = { [S in RowSection]: Rows[S][] };
export type Draft = {
  form: FormKind;
  programs: Programs;
  nextPerson: number;
  nextRow: number;
  application_date: string;
  applicant: PersonRef;
  /** A random key made once for this draft and resent on every attempt, so a retry after a
   * dropped connection cannot record the application twice (#127). */
  submission_key: string;
  /** Staff's forms: who signed what is being entered. Online, whoever files it signs it. */
  signed: SignedDraft;
  household: Answers;
  about: Record<PersonRef, Answers>;
  /** The answers of `care.ts`, of whoever asks for long-term care. */
  care: Record<PersonRef, Answers>;
} & Record<GroupingName, Grouping> &
  RowLists;

const BLANK: { [S in RowSection]: Omit<Rows[S], 'id'> } = {
  people: { given_name: '', family_name: '', birth_date: '', citizenship_status: '', disabled: '' },
  relationships: { kind: '', a: '', b: '' },
  income: {
    person: '',
    type: '',
    amount: '',
    frequency: '',
    hours_per_week: '',
    for_person: '',
    business_expenses: '',
  },
  expenses: { type: '', amount: '', frequency: '', paid_by: '' },
  resources: { type: '', value: '', owner: '', owner2: '', owed: '', use: '', licensed: '' },
  transfers: {
    by: '',
    transferred_on: '',
    equity_value: '',
    received: '',
    returned: '',
    exemption: '',
  },
  costs: { person: '', type: '', amount: '' },
  representatives: {
    person: '',
    program: '',
    name: '',
    organization: '',
    basis: '',
    signed_on: '',
    line1: '',
    city: '',
    state: '',
    zip5: '',
    sign_application: '',
    renewals: '',
    notices: '',
    all_matters: '',
    provider_or_staff: '',
    confidentiality_affirmed: '',
    for_application: '',
    for_benefits: '',
    agency_employee_or_retailer: '',
    written_approval: '',
    disqualified_for_fraud: '',
  },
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

export function emptyDraft(form: FormKind = 'snap'): Draft {
  return {
    form,
    programs: { snap: form === 'snap' ? 'yes' : '', people: {}, pregnant: [] },
    nextPerson: 2,
    nextRow: 1,
    application_date: today(),
    applicant: 'p1',
    submission_key: crypto.randomUUID(),
    household: {},
    about: {},
    care: {},
    people: [{ id: 'p1', ...BLANK.people }],
    relationships: [],
    living_together: unanswered(),
    purchase_and_prepare_together: unanswered(),
    income: [],
    expenses: [],
    resources: [],
    transfers: [],
    costs: [],
    representatives: [],
    signed: unsigned(),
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
    programs: {
      ...draft.programs,
      people: Object.fromEntries(
        Object.entries(draft.programs.people).filter(([ref]) => ref !== id),
      ),
      pregnant: draft.programs.pregnant.filter((ref) => ref !== id),
    },
    people: draft.people.filter((p) => p.id !== id),
    about: Object.fromEntries(Object.entries(draft.about).filter(([ref]) => ref !== id)),
    care: Object.fromEntries(Object.entries(draft.care).filter(([ref]) => ref !== id)),
    transfers: draft.transfers.filter((r) => r.by !== id),
    costs: draft.costs.filter((r) => r.person !== id),
    relationships: draft.relationships.filter((r) => r.a !== id && r.b !== id),
    living_together: unanswered(),
    purchase_and_prepare_together: unanswered(),
    income: draft.income
      .filter((r) => r.person !== id)
      .map((r) => (r.for_person === id ? { ...r, for_person: '' } : r)),
    expenses: draft.expenses.filter((r) => r.paid_by !== id),
    // What they owned with someone else is still the other owner's.
    resources: draft.resources
      .map((r) => (r.owner === id && r.owner2 ? { ...r, owner: r.owner2, owner2: '' } : r))
      .map((r) => (r.owner2 === id ? { ...r, owner2: '' } : r))
      .filter((r) => r.owner !== id),
    representatives: draft.representatives.filter((r) => r.person !== id),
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

export const asksSnap = (draft: Draft): boolean => draft.programs.snap === 'yes';
export const applies = (draft: Draft, ref: PersonRef, kind: MedicaidKind): boolean =>
  (draft.programs.people[ref] ?? []).includes(kind);
export const anyoneApplies = (draft: Draft, kind: MedicaidKind): boolean =>
  draft.people.some((p) => applies(draft, p.id, kind));

export const spousesOf = (draft: Draft, ref: PersonRef): PersonRef[] =>
  draft.relationships
    .filter((r) => r.kind === 'spouse' && (r.a === ref || r.b === ref))
    .map((r) => (r.a === ref ? r.b : r.a));

/** Whether someone is on an application of this program: they apply, or the spouse who lives
 * with them does; for long-term care, wherever the spouse lives. */
export function isOn(draft: Draft, ref: PersonRef, kind: 'ead' | 'msp' | 'ltss'): boolean {
  const home = groupsOf(draft, 'living_together').find((group) => group.includes(ref)) ?? [];
  const on = (s: PersonRef) => (kind === 'ltss' || home.includes(s)) && applies(draft, s, kind);
  return applies(draft, ref, kind) || spousesOf(draft, ref).some(on);
}

/** Asked with MAGI Medicaid, so it counts only while someone asks for that. */
export const isPregnant = (draft: Draft, ref: PersonRef): boolean =>
  anyoneApplies(draft, 'magi') && draft.programs.pregnant.includes(ref);

/** Who lives together, and for SNAP also who shares food. */
export const groupingsOf = (draft: Draft): GroupingName[] =>
  GROUPINGS.filter((g) => g === 'living_together' || asksSnap(draft));

/** Medicaid by the MAGI method has no resource test, so alone it asks for none. */
export const asksResources = (draft: Draft): boolean =>
  asksSnap(draft) || (['ead', 'ltss', 'msp'] as const).some((kind) => anyoneApplies(draft, kind));

/** The steps of this form: only what some program applied for asks about. */
export const stepsOf = (draft: Draft): Step[] =>
  STEPS.filter((step) => {
    if (step === 'programs' || step === 'representatives') return draft.form === 'one';
    if (step === 'care' || step === 'costs') return anyoneApplies(draft, 'ltss');
    if (step === 'transfers')
      return draft.people.some(
        ({ id }) => applies(draft, id, 'ltss') && draft.care[id]?.gave_away === 'yes',
      );
    if (step === 'expenses' || step === 'household') return asksSnap(draft);
    return step !== 'resources' || asksResources(draft);
  });
