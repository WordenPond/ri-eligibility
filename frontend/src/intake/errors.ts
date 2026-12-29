/** What is wrong with the draft, from the form's own checks or from the API's 422 response. */
import type { ApiIssue } from '../lib/api';
import type { Signer } from '../lib/onlineApplication';
import type { SnapIntakeAges } from '../lib/snapApplications';
import {
  fieldId,
  fieldNames,
  groupingsOf,
  GROUPINGS,
  groupsOf,
  anyoneApplies,
  asksSnap,
  isOn,
  parseHours,
  parseMoney,
  stepsOf,
  today,
  type Answers,
  type Draft,
  type GroupingName,
  type RowSection,
  type Step,
} from './draft';
import {
  careQuestions,
  costsOf,
  costTypesOf,
  giversOf,
  isSpecial,
  payersOf,
  saidGaveAway,
  transfersOf,
} from './care';
import { chosen } from './question';
import { householdQuestions, personQuestions, type Question } from './questions';
import { signedErrors, signedId, type Signed } from '../lib/signedForms';
import { POWERS, type RepresentativeProgram } from '../lib/representatives';

export type ErrorCode =
  | 'required'
  | 'date'
  | 'futureDate'
  | 'year'
  | 'amount'
  | 'hours'
  | 'state'
  | 'zip'
  | 'samePerson'
  | 'duplicatePair'
  | 'sameGroup'
  | 'pastDate'
  | 'ssn'
  | 'noProgram'
  | 'notAsked'
  | 'statusNeeded'
  | 'afterApplication'
  | 'noPower'
  | 'affirmNeeded'
  | 'approvalNeeded'
  | 'phone'
  | 'chooseAlone'
  | 'tooLong'
  | 'disqualified'
  | 'notApplying'
  | 'signatureNeeded'
  | 'attestNeeded'
  | 'spouseMissing'
  | 'nobodyGave'
  | 'nobodySignsMedicaid'
  | 'nobodySignsSnap'
  | 'notNamedMedicaid'
  | 'notNamedSnap'
  | 'server';

export interface FieldError {
  code: ErrorCode;
  /** The step and field to fix; null when the API didn't say. */
  step: Step | null;
  id: string | null;
  /** Translation key of the field's label. */
  label: string | null;
  /** The row the field is in. */
  row?: { section: RowSection; number: number };
  /** The API's own (English) message. */
  detail?: string;
}

const ROW_SECTIONS: RowSection[] = [
  'people',
  'relationships',
  'income',
  'expenses',
  'resources',
  'transfers',
  'costs',
  'representatives',
];
const OLDEST_YEARS = 130; // the oldest age the SNAP rules accept

/** Label key of a row's field. The two people in a relationship are named by their part in it, and
 * the amount of hourly pay is what one hour pays. */
export function labelKey(draft: Draft, section: RowSection, rowId: string, name: string): string {
  if (section === 'relationships' && name !== 'kind') {
    const kind = draft.relationships.find((r) => r.id === rowId)?.kind || 'spouse';
    return `intake.roles.${kind}.${name}`;
  }
  if (section === 'income' && name === 'amount') {
    const hourly = draft.income.find((r) => r.id === rowId)?.frequency === 'hourly';
    if (hourly) return 'intake.fields.income.hourly_rate';
  }
  return `intake.fields.${section}.${name}`;
}

function dateError(value: string): ErrorCode | null {
  if (!value) return 'date';
  const now = today();
  if (value > now) return 'futureDate';
  return Number(value.slice(0, 4)) < Number(now.slice(0, 4)) - OLDEST_YEARS ? 'year' : null;
}

const ADDRESS = ['line1', 'city', 'state', 'zip5'];

/** What is wrong with a representative's answer: what the law doesn't allow, by the box that
 * shows it (42 CFR 435.923(e); 7 CFR 273.2(n)(4)(i); 218-RICR-20-00-1 section 1.2.11(D)). */
function representativeError(
  draft: Draft,
  row: Draft['representatives'][number],
  name: string,
): ErrorCode | null {
  const value = (row[name as keyof typeof row] as string).trim();
  const program = row.program as RepresentativeProgram | '';
  if (name === 'organization') return null;
  if (ADDRESS.includes(name)) {
    if (!ADDRESS.some((n) => (row[n as keyof typeof row] as string).trim())) return null;
    if (!value) return 'required';
    if (name === 'state') return /^[A-Za-z]{2}$/.test(value) ? null : 'state';
    return name === 'zip5' && !/^\d{5}$/.test(value) ? 'zip' : null;
  }
  if (name === 'signed_on') {
    const code = dateError(value);
    if (code) return code;
    return value > draft.application_date ? 'afterApplication' : null;
  }
  if (name === 'program') {
    if (!value) return 'required';
    if (program === 'snap')
      return asksSnap(draft) && row.person === draft.applicant ? null : 'notApplying';
    return draft.programs.people[row.person]?.length ? null : 'notApplying';
  }
  if (!program) return ['person', 'name', 'basis'].includes(name) && !value ? 'required' : null;
  const powers: readonly string[] = POWERS[program];
  if (name === powers[0]) return powers.some((p) => row[p as keyof typeof row]) ? null : 'noPower';
  if (program === 'medicaid' && name === 'confidentiality_affirmed') {
    return row.provider_or_staff && !value ? 'affirmNeeded' : null;
  }
  if (program === 'snap' && name === 'written_approval') {
    return row.agency_employee_or_retailer && !value ? 'approvalNeeded' : null;
  }
  if (program === 'snap' && name === 'disqualified_for_fraud') return value ? 'disqualified' : null;
  if (['person', 'name', 'basis'].includes(name)) return value ? null : 'required';
  return null;
}

function rowErrorCode(
  draft: Draft,
  section: RowSection,
  index: number,
  name: string,
): ErrorCode | null {
  if (section === 'representatives') {
    return representativeError(
      draft,
      draft.representatives[index] as Draft['representatives'][number],
      name,
    );
  }
  if (['use', 'licensed', 'exemption'].includes(name)) return null; // may stay open (#183)
  const row = draft[section][index] as unknown as Record<string, string>;
  const value = (row[name] as string).trim();
  if (['owed', 'business_expenses', 'received', 'returned'].includes(name)) {
    return value && parseMoney(value) === null ? 'amount' : null;
  }
  if (name === 'owner2') return value && value === row.owner ? 'samePerson' : null;
  if (name === 'birth_date') return dateError(value);
  if (name === 'transferred_on') {
    const code = dateError(value);
    if (code) return code;
    return value > draft.application_date ? 'afterApplication' : null;
  }
  // Who it was, or what they pay, may no longer fit what was answered since.
  if (name === 'by') return giversOf(draft).includes(value) ? null : 'required';
  if (section === 'costs' && name === 'person')
    return payersOf(draft).includes(value) ? null : 'required';
  if (section === 'costs' && name === 'type')
    return costTypesOf(draft, row.person as string).includes(value) ? null : 'required';
  if (['amount', 'value', 'equity_value'].includes(name))
    return parseMoney(value) === null ? 'amount' : null;
  if (name === 'hours_per_week') {
    return row.frequency === 'hourly' && parseHours(value) === null ? 'hours' : null;
  }
  if (name === 'for_person') {
    if (row.type !== 'foster_care') return null; // not asked
    if (!value) return 'required';
    return value === row.person ? 'samePerson' : null;
  }
  if (section === 'relationships' && name !== 'kind' && !row.kind) return null; // not shown yet
  if (!value) return 'required';
  if (section === 'relationships' && name === 'b') {
    if (row.a === row.b) return 'samePerson';
    const pair = [row.a, row.b].sort().join();
    const earlier = draft.relationships.slice(0, index);
    if (earlier.some((r) => [r.a, r.b].sort().join() === pair)) return 'duplicatePair';
  }
  return null;
}

function rowErrors(draft: Draft, section: RowSection): FieldError[] {
  return draft[section].flatMap(({ id }, index) =>
    fieldNames(section).flatMap((name) => {
      const code = rowErrorCode(draft, section, index, name);
      return code ? [rowError(draft, section, id, name, code)] : [];
    }),
  );
}

function rowError(
  draft: Draft,
  section: RowSection,
  id: string,
  name: string,
  code: ErrorCode,
): FieldError {
  return {
    code,
    step: section,
    id: fieldId(section, id, name),
    label: labelKey(draft, section, id, name),
    row: { section, number: draft[section].findIndex((r) => r.id === id) + 1 },
  };
}

function groupingErrors(draft: Draft, name: GroupingName): FieldError[] {
  if (draft.people.length === 1) return [];
  const { everyone, groups } = draft[name];
  const error = (code: ErrorCode, id: string): FieldError => ({
    code,
    step: 'living',
    id,
    label: `intake.grouping.${name}.short`,
  });
  if (!everyone) return [error('required', name)];
  if (everyone === 'yes') return [];
  const missing = draft.people.filter((p) => !groups[p.id]);
  if (missing.length) return missing.map((p) => error('required', `${name}-${p.id}`));
  return groupsOf(draft, name).length === 1 ? [error('sameGroup', name)] : [];
}

/** A number the server hid, but for its last four digits, from someone who may not see it whole.
 * Sent back as it is, it keeps the number on record; one typed only in part has to be typed again. */
export const isMaskedSsn = (text: string): boolean => /^\u2022{3}-?\u2022{2}-?\d{4}$/.test(text);

/** The DOM id of a question's field. Like row ids, it holds no entered data. */
export const questionId = (
  name: string,
  person?: string,
  section: 'about' | 'care' = 'about',
): string => (person ? `${section}-${person}-${name}` : `household-${name}`);

function answerError(
  draft: Draft,
  { kind, optional, alone, limit }: Question,
  text: string,
): ErrorCode | null {
  if (!text) return optional ? null : 'required';
  // Ten digits, a North American number without the 1 in front.
  if (kind === 'phone')
    return /^[2-9]\d{2}[2-9]\d{6}$/.test(text.replace(/\D/g, '')) ? null : 'phone';
  if (kind === 'many')
    return chosen(text).length > 1 && chosen(text).some((v) => alone?.includes(v))
      ? 'chooseAlone'
      : null;
  if (kind === 'text' && limit && text.length > limit) return 'tooLong';
  if (kind === 'date') return dateError(text);
  if (kind === 'dueDate') return text < draft.application_date ? 'pastDate' : null;
  if (kind === 'ssn')
    return /^\d{3}[\s-]?\d{2}[\s-]?\d{4}$/.test(text) || isMaskedSsn(text) ? null : 'ssn';
  if (kind === 'money') return parseMoney(text) === null ? 'amount' : null;
  if (kind === 'hours') return parseHours(text) === null ? 'hours' : null;
  if (kind === 'state') return /^[A-Za-z]{2}$/.test(text) ? null : 'state';
  if (kind === 'zip5') return /^\d{5}$/.test(text) ? null : 'zip';
  return null;
}

function questionError(
  draft: Draft,
  { name, label }: Question,
  person?: string,
  step: 'about' | 'care' = 'about',
) {
  const at = { id: questionId(name, person, step), label };
  if (!person) return { ...at, step: 'household' as const };
  const number = draft.people.findIndex((p) => p.id === person) + 1;
  return { ...at, step, row: { section: 'people' as const, number } };
}

function answerErrors(
  draft: Draft,
  questions: Question[],
  answers: Answers = {},
  person?: string,
  step: 'about' | 'care' = 'about',
): FieldError[] {
  return questions.flatMap((question) => {
    const code = answerError(draft, question, (answers[question.name] ?? '').trim());
    return code ? [{ code, ...questionError(draft, question, person, step) }] : [];
  });
}

/** The DOM id of a program someone can ask for, or of whether they are pregnant. */
export const programId = (ref: string, name: string): string => `programs-${ref}-${name}`;
export const SNAP_ID = 'programs-snap';

function programErrors(draft: Draft): FieldError[] {
  const snap = (code: ErrorCode): FieldError[] => [
    { code, step: 'programs', id: SNAP_ID, label: 'apply.programs.snap' },
  ];
  if (!draft.programs.snap) return snap('required');
  const asking = draft.people.filter((p) => draft.programs.people[p.id]?.length);
  if (!asksSnap(draft) && !asking.length) return snap('noProgram');
  // Whoever asks for Medicaid gives a status (42 CFR 435.406). Nobody else has to.
  return asking
    .filter((p) => p.citizenship_status === 'declined')
    .map((p) => rowError(draft, 'people', p.id, 'citizenship_status', 'statusNeeded'));
}

/** People nobody's application asks about: known only once it is said who lives with whom. */
function needlessPeople(draft: Draft): FieldError[] {
  if (draft.form === 'snap' || asksSnap(draft) || anyoneApplies(draft, 'magi')) return [];
  return draft.people.flatMap(({ id }, n) =>
    (['ead', 'ltss', 'msp'] as const).some((kind) => isOn(draft, id, kind))
      ? []
      : [
          {
            code: 'notAsked' as const,
            step: 'programs' as const,
            id: programId(id, 'magi'),
            label: 'apply.programs.who',
            row: { section: 'people' as const, number: n + 1 },
          },
        ],
  );
}

const sameName = (one: string, other: string): boolean =>
  one.trim().toLowerCase().split(/\s+/).join(' ') ===
  other.trim().toLowerCase().split(/\s+/).join(' ');

/** The programs asked for that nobody (by this name, if one is given) is named to sign for, as the
 * API checks it (42 CFR 435.923(b)(1), (4); 7 CFR 273.2(n)(1)). */
function notNamedFor(draft: Draft, name?: string): RepresentativeProgram[] {
  const asked: RepresentativeProgram[] = [
    ...(draft.people.some((p) => draft.programs.people[p.id]?.length)
      ? (['medicaid'] as const)
      : []),
    ...(asksSnap(draft) ? (['snap'] as const) : []),
  ];
  return asked.filter(
    (program) =>
      !draft.representatives.some(
        (r) =>
          r.program === program &&
          (name === undefined || sameName(r.name, name)) &&
          (program === 'snap' ? r.for_application : r.sign_application || r.all_matters),
      ),
  );
}

/** A representative who files online is on the form, named to sign for each program asked for. */
const nobodySigns = (draft: Draft): FieldError[] =>
  notNamedFor(draft).map((program) => ({
    code: program === 'snap' ? 'nobodySignsSnap' : 'nobodySignsMedicaid',
    step: 'representatives',
    id: 'representatives-add',
    label: null,
  }));

/** What is missing about someone's care. A husband or wife has to be on the form, wherever they
 * live: what a couple own and earn protects the one who stays at home. */
function careErrors(draft: Draft, id: string): FieldError[] {
  const questions = careQuestions(draft, id);
  const married = questions.find((q) => q.name === 'married');
  return [
    ...answerErrors(draft, questions, draft.care[id], id, 'care'),
    ...(married && draft.care[id]?.married === 'yes'
      ? [{ code: 'spouseMissing' as const, ...questionError(draft, married, id, 'care') }]
      : []),
  ];
}

/** Whoever said that something was given away lists it: an empty list would say nothing was. */
const nothingListed = (draft: Draft): FieldError[] =>
  draft.people
    .filter(({ id }) => saidGaveAway(draft, id) && !transfersOf(draft, id).length)
    .map(({ id }) => ({
      code: 'nobodyGave',
      step: 'transfers',
      id: 'transfers-add',
      label: null,
      row: { section: 'people', number: draft.people.findIndex((p) => p.id === id) + 1 },
    }));

export function validateStep(
  draft: Draft,
  step: Step,
  ages: SnapIntakeAges | null,
  signer: Signer = 'applicant',
): FieldError[] {
  if (step === 'review') {
    return signedErrors(draft.signed).map(({ id, field, code }) => ({
      ...{ code, id, step },
      label: `signedForms.fields.${field}`,
    }));
  }
  if (step === 'representatives') {
    const wrong = rowErrors(draft, step);
    return wrong.length || signer === 'applicant' ? wrong : nobodySigns(draft);
  }
  if (step === 'household') {
    return answerErrors(draft, householdQuestions(draft, ages), draft.household);
  }
  if (step === 'about') {
    return draft.people.flatMap(({ id }) =>
      answerErrors(draft, personQuestions(draft, id, ages), draft.about[id], id),
    );
  }
  if (step === 'care') return draft.people.flatMap(({ id }) => careErrors(draft, id));
  if (step === 'transfers') return [...rowErrors(draft, step), ...nothingListed(draft)];
  if (step === 'programs') return programErrors(draft);
  if (step === 'living') {
    const unsaid = groupingsOf(draft).flatMap((g) => groupingErrors(draft, g));
    return unsaid.length ? unsaid : needlessPeople(draft);
  }
  if (step !== 'people') return rowErrors(draft, step);
  const top = (id: 'application_date' | 'applicant', code: ErrorCode | null): FieldError[] =>
    code ? [{ code, step: 'people', id, label: `intake.fields.${id}` }] : [];
  return [
    ...top('application_date', dateError(draft.application_date)),
    ...rowErrors(draft, 'people'),
    ...top('applicant', draft.applicant ? null : 'required'),
  ];
}

export const validateAll = (
  draft: Draft,
  ages: SnapIntakeAges | null,
  signer: Signer = 'applicant',
): FieldError[] => stepsOf(draft).flatMap((s) => validateStep(draft, s, ages, signer));

/** Ties a FastAPI validation error to the field it is about, through its `loc`. */
/** The ids of the signature's fields, on the review of the application filed online. */
export const SIGNATURE_NAME = 'signature-name';
export const SIGNATURE_ATTESTED = 'signature-attested';

const notNamed = (program: RepresentativeProgram): FieldError => ({
  code: program === 'snap' ? 'notNamedSnap' : 'notNamedMedicaid',
  step: 'review',
  id: SIGNATURE_NAME,
  label: 'applyOnline.sign.name',
});

/** What whoever files online still has to do to sign: agree to the attestation, and type their
 * name; a representative, the name they are on the form by. */
export function signingErrors(
  draft: Draft,
  { name, attested }: { name: string; attested: boolean },
  signer: Signer,
): FieldError[] {
  const at = { step: 'review' as const };
  return [
    ...(attested
      ? []
      : [
          {
            ...at,
            code: 'attestNeeded' as const,
            id: SIGNATURE_ATTESTED,
            label: 'applyOnline.sign.agree',
          },
        ]),
    ...(name.trim()
      ? signer === 'representative'
        ? notNamedFor(draft, name).map(notNamed)
        : []
      : [
          {
            ...at,
            code: 'signatureNeeded' as const,
            id: SIGNATURE_NAME,
            label: 'applyOnline.sign.name',
          },
        ]),
  ];
}

/** Where the API's error about someone's care is on the form: `at` is its place in their
 * answers. */
function careIssue(
  draft: Draft,
  person: string,
  at: (string | number)[],
  server: { code: 'server'; detail: string },
): FieldError {
  const row = (section: 'transfers' | 'costs', id: string | undefined, name: string) =>
    id ? { ...rowError(draft, section, id, name, 'server'), ...server } : null;
  const field = (section: 'transfers' | 'costs', name: unknown) =>
    fieldNames(section).find((n) => n === name) ?? (fieldNames(section)[0] as string);
  const costs = costsOf(draft, person);
  const listed =
    at[0] === 'transfers'
      ? row('transfers', transfersOf(draft, person)[Number(at[1])]?.id, field('transfers', at[2]))
      : at[1] === 'expenses'
        ? row(
            'costs',
            costs.filter((c) => !isSpecial(c.type))[Number(at[2])]?.id,
            field('costs', at[3]),
          )
        : at[1] === 'special'
          ? row('costs', costs.find((c) => c.type === at[2])?.id, 'amount')
          : null;
  if (listed) return listed;
  const questions = careQuestions(draft, person);
  const question =
    questions.find((q) => at.length > 0 && at.every((step, i) => q.path[i] === step)) ??
    (questions[0] as Question);
  return { ...server, ...questionError(draft, question, person, 'care') };
}

export function fromIssue(draft: Draft, issue: ApiIssue, ages: SnapIntakeAges | null): FieldError {
  const { msg } = issue;
  if (issue.type === 'not_designated_medicaid') return notNamed('medicaid');
  if (issue.type === 'not_designated_snap') return notNamed('snap');
  if (issue.loc[1] === 'signed') {
    const field = (issue.loc[2] ?? 'signed_as') as keyof Signed;
    const label = `signedForms.fields.${field}`;
    return { code: 'server', detail: msg, step: 'review', id: signedId(field), label };
  }
  if (issue.loc[1] === 'signature') {
    const id = issue.loc[2] === 'attested' ? SIGNATURE_ATTESTED : SIGNATURE_NAME;
    const label = id === SIGNATURE_NAME ? 'applyOnline.sign.name' : 'applyOnline.sign.agree';
    return { code: 'server', detail: msg, step: 'review', id, label };
  }
  // What only SNAP asks is under `snap` in the application for several programs.
  const loc = issue.loc[1] === 'snap' ? ['body', ...issue.loc.slice(2)] : issue.loc;
  const [, section, index, name] = loc; // loc[0] is "body"
  const server = { code: 'server', detail: msg } as const;
  // The first question at that place, such as the street when the address can't be used.
  // A finding is sent as a list, so its place says only that it is one.
  const among = (questions: Question[], path: (string | number)[]) =>
    path.length > 0 &&
    questions.find((q) =>
      path[0] === 'findings'
        ? q.path[0] === 'findings'
        : path.every((step, i) => q.path[i] === step),
    );
  if (section === 'household') {
    const question = among(householdQuestions(draft, ages), loc.slice(2));
    if (question) return { ...server, ...questionError(draft, question) };
  }
  const person = section === 'people' && typeof index === 'number' && draft.people[index]?.id;
  if (person) {
    if (name === 'applying_for') {
      const row = { section: 'people' as const, number: (index as number) + 1 };
      const id = programId(person, 'magi');
      return { ...server, step: 'programs', id, label: 'apply.programs.who', row };
    }
    if (name === 'ltss') return careIssue(draft, person, loc.slice(4), server);
    const question = among(personQuestions(draft, person, ages), loc.slice(3));
    if (question) return { ...server, ...questionError(draft, question, person) };
  }
  if (section === 'application_date' || section === 'applicant') {
    return { ...server, step: 'people', id: section, label: `intake.fields.${section}` };
  }
  const grouping = GROUPINGS.find((g) => g === section);
  if (grouping) {
    const label = `intake.grouping.${grouping}.short`;
    return { ...server, step: 'living', id: grouping, label };
  }
  const rows = ROW_SECTIONS.find((s) => s === section);
  const row = rows && typeof index === 'number' ? draft[rows][index] : undefined;
  if (rows && row) {
    const names = fieldNames(rows);
    const owner = loc[4] === 1 ? 'owner2' : 'owner';
    const named = name === 'owners' ? owner : name === 'address' ? loc[4] : name;
    const field = names.find((n) => n === named) ?? (names[0] as string);
    return { ...rowError(draft, rows, row.id, field, 'server'), ...server };
  }
  return { ...server, step: null, id: null, label: null };
}
