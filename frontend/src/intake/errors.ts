/** What is wrong with the draft, from the form's own checks or from the API's 422 response. */
import type { ApiIssue } from '../lib/api';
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
import { householdQuestions, personQuestions, type Question } from './questions';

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

const ROW_SECTIONS: RowSection[] = ['people', 'relationships', 'income', 'expenses', 'resources'];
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

function rowErrorCode(
  draft: Draft,
  section: RowSection,
  index: number,
  name: string,
): ErrorCode | null {
  if (name === 'use' || name === 'licensed') return null; // may stay open (#183)
  const row = draft[section][index] as unknown as Record<string, string>;
  const value = (row[name] as string).trim();
  if (name === 'owed' || name === 'business_expenses') {
    return value && parseMoney(value) === null ? 'amount' : null;
  }
  if (name === 'owner2') return value && value === row.owner ? 'samePerson' : null;
  if (name === 'birth_date') return dateError(value);
  if (name === 'amount' || name === 'value') return parseMoney(value) === null ? 'amount' : null;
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

/** The DOM id of a question's field. Like row ids, it holds no entered data. */
export const questionId = (name: string, person?: string): string =>
  person ? `about-${person}-${name}` : `household-${name}`;

function answerError(draft: Draft, { kind, optional }: Question, text: string): ErrorCode | null {
  if (!text) return optional ? null : 'required';
  if (kind === 'date') return dateError(text);
  if (kind === 'dueDate') return text < draft.application_date ? 'pastDate' : null;
  if (kind === 'ssn') return /^\d{3}[\s-]?\d{2}[\s-]?\d{4}$/.test(text) ? null : 'ssn';
  if (kind === 'hours') return parseHours(text) === null ? 'hours' : null;
  if (kind === 'state') return /^[A-Za-z]{2}$/.test(text) ? null : 'state';
  if (kind === 'zip5') return /^\d{5}$/.test(text) ? null : 'zip';
  return null;
}

function questionError(draft: Draft, { name, label }: Question, person?: string) {
  const at = { id: questionId(name, person), label };
  if (!person) return { ...at, step: 'household' as const };
  const number = draft.people.findIndex((p) => p.id === person) + 1;
  return { ...at, step: 'about' as const, row: { section: 'people' as const, number } };
}

function answerErrors(
  draft: Draft,
  questions: Question[],
  answers: Answers = {},
  person?: string,
): FieldError[] {
  return questions.flatMap((question) => {
    const code = answerError(draft, question, (answers[question.name] ?? '').trim());
    return code ? [{ code, ...questionError(draft, question, person) }] : [];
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
    isOn(draft, id, 'ead') || isOn(draft, id, 'msp')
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

export function validateStep(draft: Draft, step: Step, ages: SnapIntakeAges | null): FieldError[] {
  if (step === 'review') return [];
  if (step === 'household') {
    return answerErrors(draft, householdQuestions(draft, ages), draft.household);
  }
  if (step === 'about') {
    return draft.people.flatMap(({ id }) =>
      answerErrors(draft, personQuestions(draft, id, ages), draft.about[id], id),
    );
  }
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

export const validateAll = (draft: Draft, ages: SnapIntakeAges | null): FieldError[] =>
  stepsOf(draft).flatMap((s) => validateStep(draft, s, ages));

/** Ties a FastAPI validation error to the field it is about, through its `loc`. */
export function fromIssue(draft: Draft, issue: ApiIssue, ages: SnapIntakeAges | null): FieldError {
  const { msg } = issue;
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
    const field =
      names.find((n) => n === (name === 'owners' ? owner : name)) ?? (names[0] as string);
    return { ...rowError(draft, rows, row.id, field, 'server'), ...server };
  }
  return { ...server, step: null, id: null, label: null };
}
