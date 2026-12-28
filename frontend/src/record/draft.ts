/**
 * What a worker has entered in one form, what is wrong with it, and the request it makes.
 *
 * A draft holds only what was entered, never a copy of the record. So what is on record can be read
 * again without losing anything, and a question that nobody touched is left out of the request.
 * It lives in React state only. A Social Security number is not in it at all (see SsnNumber).
 */
import { parseHours, parseMoney, today } from '../intake/draft';
import type { Value } from '../lib/determinations';
import type { AnswerBody, Answers, AnswerWith, SnapRecord } from '../lib/snapAnswers';
import {
  mayBeIncluded,
  ADDRESS_LINES,
  ownersOf,
  QUESTIONS,
  type Owner,
  type Question,
} from './questions';

/** Entered values by the id of their field: `weekly_hours`, `address.city`. */
export type Draft = Record<string, string>;

/** The choice that says that nobody knows. No API value has this name. */
export const UNKNOWN = 'nobody_knows';

export type ErrorCode =
  | 'required'
  | 'neededTogether'
  | 'date'
  | 'futureDate'
  | 'year'
  | 'amount'
  | 'hours'
  | 'count'
  | 'share'
  | 'state'
  | 'zip'
  | 'ssn'
  | 'chooseSome'
  | 'cannotClear'
  | 'samePerson'
  | 'nothing'
  | 'notAChange'
  | 'gone';

export interface Problem {
  /** The id of the field, or null when it is about the whole form. */
  id: string | null;
  code: ErrorCode;
}

type Reading =
  | { state: 'open' } // nobody has touched it
  | { state: 'unknown' }
  | { state: 'answer'; value: Value }
  | { state: 'wrong'; problems: Problem[] };

const OPEN: Reading = { state: 'open' };
const answer = (value: Value): Reading => ({ state: 'answer', value });
const wrong = (id: string, code: ErrorCode): Reading => ({
  state: 'wrong',
  problems: [{ id, code }],
});

const OLDEST_YEARS = 130;

export function dateError(value: string): ErrorCode | null {
  if (!/^\d{4}-\d\d-\d\d$/.test(value)) return 'date';
  if (value > today()) return 'futureDate';
  return Number(value.slice(0, 4)) < Number(today().slice(0, 4)) - OLDEST_YEARS ? 'year' : null;
}

const readDate = (id: string, value: string): Reading => {
  const code = dateError(value);
  return code ? wrong(id, code) : answer(value);
};

/** "33.33" percent is a share of "0.3333". */
export function parseShare(text: string): string | null {
  const percent = text.replace(/\s*%$/, '');
  if (!/^\d{1,3}(\.\d{1,2})?$/.test(percent)) return null;
  const share = Number(percent) / 100;
  return share > 0 && share <= 1 ? String(Number(share.toFixed(4))) : null;
}

export const itemsOf = (text: string | undefined): string[] => (text ? text.split(',') : []);

function readAddress(draft: Draft): Reading {
  const value = (line: string) => (draft[`address.${line}`] ?? '').trim();
  if (ADDRESS_LINES.every((line) => !value(line))) return OPEN;
  const problems: Problem[] = [];
  const check = (line: string, right: boolean, code: ErrorCode) => {
    if (!right) problems.push({ id: `address.${line}`, code });
  };
  check('line1', !!value('line1'), 'required');
  check('city', !!value('city'), 'required');
  check('state', /^[a-z]{2}$/i.test(value('state')), 'state');
  check('zip5', /^\d{5}$/.test(value('zip5')), 'zip');
  if (problems.length) return { state: 'wrong', problems };
  return answer({
    line1: value('line1'),
    ...(value('line2') && { line2: value('line2') }),
    city: value('city'),
    state: value('state').toUpperCase(),
    zip5: value('zip5'),
  });
}

/** Whether a person is marked as an owner: what was entered or, before that, what is on record. */
export const isOwner = (draft: Draft, owners: Owner[], person: string): boolean =>
  (draft[`owners.${person}`] ?? (owners.some((o) => o.person_id === person) ? 'yes' : '')) ===
  'yes';

/** All owners are sent together, so what nobody touched is taken from the record. */
function readOwners(draft: Draft, owners: Owner[], people: string[], all: boolean): Reading {
  const touched = Object.keys(draft).some((id) => id.startsWith('owners.'));
  if (!touched && !all) return OPEN;
  const problems: Problem[] = [];
  const sent = people
    .filter((person) => isOwner(draft, owners, person))
    .map((person) => {
      const known = owners.find((o) => o.person_id === person);
      const id = `owners.${person}`;
      const typed = (draft[`${id}.share`] ?? '').trim();
      const share = typed ? parseShare(typed) : known?.share;
      const access = draft[`${id}.can_access`] ?? '';
      const can_access = access ? access === 'yes' : known?.can_access;
      if (!share) problems.push({ id: `${id}.share`, code: 'share' });
      if (can_access === undefined || can_access === null)
        problems.push({ id: `${id}.can_access`, code: 'required' });
      return { person_id: person, share: share ?? '', can_access: can_access === true };
    });
  if (!sent.length) return wrong(`owners.${people[0]}`, 'chooseSome');
  return problems.length ? { state: 'wrong', problems } : answer(sent);
}

function read(
  question: Question,
  draft: Draft,
  record: Answers,
  people: string[],
  all: boolean,
): Reading {
  const { name, kind } = question;
  if (kind === 'address') return readAddress(draft);
  if (kind === 'owners') return readOwners(draft, ownersOf(record[name]), people, all);
  const value = (draft[name] ?? '').trim();
  if (value === UNKNOWN) return { state: 'unknown' };
  if (!value) return OPEN;
  switch (kind) {
    case 'yesNo':
    case 'onlyYes':
      return answer(value === 'yes');
    case 'date':
      return readDate(name, value);
    case 'dateOrNone':
      return value === 'none'
        ? answer('none')
        : readDate(`${name}.date`, draft[`${name}.date`] ?? '');
    case 'money': {
      const amount = parseMoney(value);
      return amount === null ? wrong(name, 'amount') : answer(amount);
    }
    case 'hours': {
      const hours = parseHours(value);
      return hours === null ? wrong(name, 'hours') : answer(hours);
    }
    case 'count':
      return /^\d{1,3}$/.test(value) && Number(value) <= 200
        ? answer(Number(value))
        : wrong(name, 'count');
    case 'several':
    case 'months': {
      if (value === 'none') return answer([]);
      const items = itemsOf(draft[`${name}.items`]);
      return items.length ? answer(items) : wrong(name, 'chooseSome');
    }
    default:
      return answer(value);
  }
}

/** The answers as they would be after recording. A question can depend on another's. */
export function after(request: AnswerWith['request'], draft: Draft, record: Answers): Answers {
  const entered = QUESTIONS[request].flatMap((q): [string, Value][] => {
    if (q.kind === 'owners' || q.kind === 'address') return [];
    const found = read(q, draft, record, [], false);
    if (found.state === 'unknown') return q.clears ? [[q.name, null]] : [];
    return found.state === 'answer' ? [[q.name, found.value]] : [];
  });
  return { ...record, ...Object.fromEntries(entered) };
}

/**
 * Whether the household still has to be asked if it wants to include someone. A decision asks that
 * only if it makes a difference. Asking right away can save the household another round.
 */
export function stillToAsk(request: AnswerWith['request'], draft: Draft, record: Answers): boolean {
  const { joins_household, ...answers } = after(request, draft, record);
  return (
    request === 'living-situation' && mayBeIncluded(answers) && (joins_household ?? null) === null
  );
}

/**
 * The answer that the API always refuses for the applicant, who lives in their own home. That somebody
 * eats with them is recorded for that person.
 */
export function refusedOfApplicant(
  request: AnswerWith['request'],
  record: Answers,
): 'yes' | 'no' | null {
  if (request === 'lives-together') return 'no';
  return request === 'eats-together' && record.together !== true ? 'yes' : null;
}

/** The questions that apply, given the answers so far. */
export function questionsOf(
  request: AnswerWith['request'],
  draft: Draft,
  record: Answers,
): Question[] {
  const answers = after(request, draft, record);
  return QUESTIONS[request].filter((q) => !q.when || q.when(answers));
}

const SETTLED = ['verified', 'reasonably_compatible', 'not_required'];
export const isSettled = (record: SnapRecord | undefined): boolean =>
  !!record && SETTLED.includes(record.verification);

/**
 * Whether matches in the disqualification records are added or taken off. The contract ties that to
 * proof, so the form says what will happen instead of asking.
 */
export function matchesOf(draft: Draft, record: SnapRecord | undefined) {
  const before = itemsOf((record?.answers.disqualifications as string[] | undefined)?.join());
  const chosen = draft.disqualifications;
  const now = chosen === 'some' ? itemsOf(draft['disqualifications.items']) : [];
  const answered = chosen === 'some' || chosen === 'none';
  const added = now.some((m) => !before.includes(m));
  return { answered, added, verified: answered && (!added || isSettled(record)) };
}

/** Whether the form only takes answers back, so that there is nothing to prove. */
const onlyTakesBack = (request: AnswerWith['request'], draft: Draft): boolean => {
  const touched = QUESTIONS[request].map((q) => draft[q.name]).filter(Boolean);
  return touched.length > 0 && touched.every((value) => value === UNKNOWN);
};

/** Whether a form asks if there is proof. Some know without asking. */
export const asksForProof = (request: AnswerWith['request'], draft: Draft): boolean =>
  request !== 'disqualifications' &&
  request !== 'interview' && // the worker's own record (#45)
  !(request === 'ssn' && draft.number !== 'no') &&
  !onlyTakesBack(request, draft);

/** Whether an answer claims something. A "no" or a zero has nothing to prove. */
const claims = (value: Value | undefined): boolean =>
  Array.isArray(value) ? value.length > 0 : value !== false && value !== '0' && value !== 'none';

/**
 * The answers that may need proof before a record is verified. All of them do to settle a
 * contradiction, or if the record is about one thing.
 */
export const toProve = (record: SnapRecord): string[] => {
  const needsAll =
    record.verification === 'discrepant' || (ABOUT_ONE_THING as string[]).includes(record.kind);
  return unproved(record).filter((name) => needsAll || claims(record.answers[name]));
};

/** The answers on record that nobody has proved yet, on a record that isn't verified. */
export const unproved = ({ answers, proved }: SnapRecord): string[] =>
  Object.keys(answers).filter((name) => answers[name] !== null && !proved.includes(name));

/** Whether there are answers on record whose proof would be something of its own. */
export const hasMoreToProve = (request: AnswerWith['request'], record: SnapRecord | undefined) =>
  !['resources', 'ssn', 'disqualifications'].includes(request) &&
  !!record &&
  !isSettled(record) &&
  unproved(record).length > 0;

/** Records about one thing. Another value has to be proved again, so it isn't verified anymore. */
export const ABOUT_ONE_THING: AnswerWith['request'][] = ['home', 'income', 'expenses', 'resources'];

/** What the API takes as an answer only, never as a change from a day (``AnswerIn``, not
 * ``ChangeIn``): it refuses a ``changed_on``. */
export const NO_CHANGES: AnswerWith['request'][] = [
  'identity',
  'status-declined',
  'birth-date',
  'ssn',
  'disability-benefits',
  'disqualifications',
  'relationships',
  'resources',
  'interview',
];

export const emptyDraft = (): Draft => ({ reported_on: today() });

/** Whether something other than the date was entered, which leaving the page would lose. */
export const isDirty = (draft: Draft): boolean =>
  Object.entries(draft).some(([id, value]) => id !== 'reported_on' && !!value);

// Without a meaning once another answer changes, but the API can't clear them.
const KEPT = ['address', 'extension_months'];

const isSame = (a: Value, b: Value | undefined): boolean =>
  JSON.stringify(a) === JSON.stringify(b ?? null);

export interface Form {
  request: AnswerWith['request'];
  draft: Draft;
  /** What is on record now. */
  record: SnapRecord | undefined;
  /** Everyone on the application. */
  people: string[];
  applied: string;
  /** The Social Security number, which is in no draft. */
  ssn?: string;
  /** Who gets a new income or pays a new bill. */
  person?: string | null;
}

const ITEMS: AnswerWith['request'][] = ['income', 'expenses', 'resources'];

/** Whether the form asks the day something changed: a new income, expense or resource always
 * may have, an answer only where the API takes it as a change. */
export const asksChangedOn = (request: AnswerWith['request'], record: SnapRecord | undefined) =>
  !NO_CHANGES.includes(request) || (!record && ITEMS.includes(request));

/** What a new income, bill or resource can't do without (#182). */
const NEW_ITEM_NEEDS: Partial<Record<AnswerWith['request'], string[]>> = {
  income: ['type', 'amount', 'frequency'],
  expenses: ['type', 'amount', 'frequency'],
  resources: ['type', 'value', 'owners'],
};

/** The request for a draft, or what is wrong with it. */
export function build(form: Form): { body: AnswerBody } | { problems: Problem[] } {
  const { request, draft, record, people } = form;
  const problems: Problem[] = [];
  const known = record?.answers ?? {};
  const isKnown = (name: string) => known[name] !== null && known[name] !== undefined;
  const answers: Answers = {};

  const asksProof = asksForProof(request, draft);
  const verified =
    request === 'disqualifications'
      ? matchesOf(draft, record).verified
      : asksProof && (draft.proof === 'yes' || draft.proof === 'all');
  const questions = questionsOf(request, draft, known);
  // With proof of the rest too, it is sent along. A resource is only ever proved as a whole.
  const all = verified && !isSettled(record) && (draft.proof === 'all' || request === 'resources');

  if (request === 'ssn') readSsn(form, answers, problems);
  else
    for (const q of questions) {
      const found = read(q, draft, known, people, all);
      if (found.state === 'wrong') problems.push(...found.problems);
      if (found.state === 'answer') answers[q.name] = found.value;
      if (found.state === 'unknown' && isKnown(q.name)) {
        if (q.clears) answers[q.name] = null;
        else problems.push({ id: q.name, code: 'cannotClear' });
      }
    }
  const isNew = Object.entries(answers).some(([name, value]) => !isSame(value, known[name]));
  if (!problems.length && !isNew && !all && !(verified && Object.keys(answers).length))
    return { problems: [{ id: null, code: 'nothing' }] };

  for (const q of QUESTIONS[request]) {
    if (!isKnown(q.name) || q.name in answers || request === 'ssn') continue;
    if (questions.includes(q)) {
      // Nothing has to be proved twice. A resource is the exception: its request needs the whole.
      const isProved = request !== 'resources' && !!record?.proved.includes(q.name);
      if ((all && !isProved) || request === 'relationships')
        answers[q.name] = known[q.name] as Value;
    } else if (!KEPT.includes(q.name)) {
      answers[q.name] = null; // an answer took its meaning away, such as hours when paid by the month
    }
  }

  // A new income, bill or resource: what it is, and whose it is.
  const adds = !record && ITEMS.includes(request);
  if (adds) {
    const missing = (NEW_ITEM_NEEDS[request] ?? []).filter(
      (name) => answers[name] === undefined || answers[name] === null,
    );
    const isWrong = new Set(problems.map((p) => p.id?.split('.')[0]));
    for (const name of missing.filter((n) => !isWrong.has(n))) {
      const question = QUESTIONS[request].find((q) => q.name === name);
      problems.push({ id: question ? firstId(question, people) : name, code: 'required' });
    }
    if (request === 'income') answers.person_id = form.person ?? null;
    if (request === 'expenses') answers.paid_by = form.person ?? null;
  }

  const wrongIds = new Set(problems.map((p) => p.id?.split('.')[0]));
  for (const q of questions) {
    const needed = q.needed === 'always' || (q.needed === 'withProof' && verified);
    const there = q.name in answers ? answers[q.name] !== null : isKnown(q.name);
    if (needed && !there && !wrongIds.has(q.name))
      problems.push({ id: firstId(q, people), code: 'neededTogether' });
  }
  if (request === 'relationships' && answers.a && answers.a === answers.b)
    problems.push({ id: 'b', code: 'samePerson' });

  if (asksProof && !draft.proof) problems.push({ id: 'proof', code: 'required' });
  const asksSource = verified || request === 'disqualifications';
  if (asksSource && !draft.source) problems.push({ id: 'source', code: 'required' });
  const reported = dateError(draft.reported_on ?? '');
  if (reported) problems.push({ id: 'reported_on', code: reported });
  const changed = asksChangedOn(request, record) ? (draft.changed_on ?? '') : '';
  if (changed) {
    const code = dateError(changed) ?? (changed <= form.applied ? 'notAChange' : null);
    if (code) problems.push({ id: 'changed_on', code });
  }
  if (problems.length) return { problems };
  return {
    body: {
      answers,
      source: asksSource ? (draft.source as string) : 'self_attested',
      reported_on: draft.reported_on as string,
      verified,
      version: record?.version ?? null,
      ...(changed && { changed_on: changed }),
    },
  };
}

/** The field to go to when a question with several has no answer. */
export function firstId({ kind, name }: Question, people: string[]): string {
  if (kind === 'address') return 'address.line1';
  return kind === 'owners' ? `owners.${people[0]}` : name;
}

/** A number, why there is none, or that nobody knows. */
function readSsn({ draft, ssn = '' }: Form, answers: Answers, problems: Problem[]): void {
  if (draft.number === 'yes') {
    const digits = ssn.replace(/[\s-]/g, '');
    if (/^\d{9}$/.test(digits)) answers.number = digits;
    else problems.push({ id: 'ssn', code: 'ssn' });
  }
  if (draft.number === 'no') {
    if (draft.status) answers.status = draft.status;
    else problems.push({ id: 'status', code: 'required' });
  }
}
