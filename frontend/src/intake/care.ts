/**
 * What the application for several programs asks about someone who asks for long-term care (#42),
 * as rows of the same table as `questions.ts`: docs/architecture/one-application.md. The fields
 * are those of `people[].ltss` in the contract. What the State's assessment found isn't asked: a
 * worker records it after filing (docs/architecture/ltss-application.md#answers-after-filing).
 */
import { HEALTH_INSURANCE, HOME_COSTS, monthsAround } from '../lib/ssiApplications';
import { applies, spousesOf, type Draft, type Rows } from './draft';
import { UNKNOWN, yesNo, type Question } from './question';

const IN_ORDER = ['home_and_community', 'nursing_facility', 'icf_idd', 'long_term_hospital'];

/** Costs beside those of a home and of health insurance: each is one amount in the contract. */
export const SPECIAL_COSTS = [
  'guardianship',
  'guardianship_legal',
  'guardian_ad_litem',
  'ordered',
] as const;
/** What anyone can say of where something went. The other two reasons a gift causes no penalty
 * (`intended_fair_value`, `not_to_qualify`) are for the State to find: a worker records them. */
export const GIVEN_TO = [
  'home_to_spouse',
  'home_to_child_under_21',
  'home_to_blind_or_disabled_child',
  'home_to_sibling_with_equity',
  'home_to_caregiver_child',
  'to_spouse',
  'to_blind_or_disabled_child',
  'trust_for_disabled_under_65',
] as const;

const label = (name: string) => `apply.care.fields.${name}`;
const hint = (name: string) => `apply.care.hints.${name}`;
const ask = (path: string[], hinted = false): Question => {
  const name = path.at(-1) as string;
  return yesNo(path, label(name), hinted ? hint(name) : undefined);
};
const money = (path: string[]): Question => {
  const name = path.at(-1) as string;
  return { name, kind: 'money', label: label(name), hint: hint(name), path, optional: true };
};

const MARRIED: Question = {
  ...ask(['married'], true),
  knowable: false,
  unsent: true,
};
const SETTING: Question = {
  name: 'setting',
  kind: 'choice',
  label: label('setting'),
  hint: hint('setting'),
  values: IN_ORDER,
  words: 'ltss.apply.care.settings',
  path: ['setting'],
  knowable: false,
};
const LIVING: Question = {
  name: 'living',
  kind: 'choice',
  label: label('living'),
  values: ['own', 'anothers', 'assisted_living'],
  words: 'ltss.apply.share.livings',
  path: ['share', 'living'],
  knowable: false,
};
const FACILITY: Question = {
  name: 'facility_name',
  kind: 'text',
  label: label('facility_name'),
  hint: hint('facility_name'),
  path: ['share', 'facility', 'name'],
  limit: 100,
  optional: true,
};
const ADMITTED: Question = {
  name: 'admitted_on',
  kind: 'date',
  label: label('admitted_on'),
  path: ['share', 'facility', 'admitted_on'],
};
const RETURN = ask(['share', 'home', 'return_certified'], true);
const AT_HOME: Question = {
  ...ask(['share', 'home', 'someone_at_home']),
  knowable: false,
};
const EARLIER: Question = {
  name: 'retroactive_from',
  kind: 'month',
  label: label('retroactive_from'),
  hint: hint('retroactive_from'),
  path: ['retroactive_from'],
  optional: true,
  empty: 'apply.care.notAsked',
};

const settingOf = (draft: Draft, ref: string) => draft.care[ref]?.setting ?? '';
const inFacility = (draft: Draft, ref: string) =>
  !['', 'home_and_community'].includes(settingOf(draft, ref));

/** A spouse who doesn't ask for long-term care themself: what the couple own and earn protects
 * the one who stays at home. */
export const spouseAtHome = (draft: Draft, ref: string): boolean =>
  spousesOf(draft, ref).some((s) => !applies(draft, s, 'ltss'));

/** Whether someone may keep their home while they are in a facility: nobody with a spouse at
 * home, and only one of two spouses who both ask for care (210-RICR-50-00-8 section 8.8(A)). */
function mayKeepHome(draft: Draft, ref: string): boolean {
  if (!inFacility(draft, ref) || spouseAtHome(draft, ref)) return false;
  const order = draft.people.map((p) => p.id);
  return !spousesOf(draft, ref).some(
    (s) =>
      order.indexOf(s) < order.indexOf(ref) &&
      inFacility(draft, s) &&
      ['yes', UNKNOWN].includes(draft.care[s]?.return_certified ?? ''),
  );
}

/** The first days of the months before the month of application, latest first. */
export const monthsBefore = (applied: string): string[] =>
  /^\d{4}-\d\d-\d\d$/.test(applied)
    ? monthsAround('ltss', applied, applied)
        .filter((first) => first < applied.slice(0, 8) + '01')
        .reverse()
    : [];

export function careQuestions(draft: Draft, ref: string): Question[] {
  if (!applies(draft, ref, 'ltss')) return [];
  const answers = draft.care[ref] ?? {};
  const spouse = spousesOf(draft, ref).length > 0;
  const atHome = spouseAtHome(draft, ref);
  const gaveAway = ask(['gave_away'], true);
  const kept = mayKeepHome(draft, ref);
  const when = (asked: boolean, ...questions: Question[]) => (asked ? questions : []);
  return [
    ...when(!spouse, MARRIED),
    SETTING,
    ...when(answers.setting === 'home_and_community', LIVING),
    ...when(
      answers.setting === 'home_and_community' && answers.living === 'assisted_living',
      ask(['share', 'double_room']),
    ),
    ...when(inFacility(draft, ref), FACILITY),
    ...when(inFacility(draft, ref) && !!answers.facility_name?.trim(), ADMITTED),
    ...when(kept, RETURN),
    ...when(kept && ['yes', UNKNOWN].includes(answers.return_certified ?? ''), AT_HOME),
    money(['medical_expenses']),
    { ...gaveAway, unsent: true, ...(atHome && { label: label('gave_away_couple') }) },
    { ...EARLIER, values: monthsBefore(draft.application_date) },
    ask(['share', 'dependent_family'], true),
    ask(['share', 'ssi_1619b'], true),
    ...when(atHome, money(['share', 'spousal_allowance_ordered'])),
  ];
}

// -- what was given away, and monthly costs -------------------------------------------------------

/** On whose answers something of this person's goes: their own when they ask for long-term care,
 * or else the spouse's who does. '' if neither. */
export const careOf = (draft: Draft, ref: string): string =>
  applies(draft, ref, 'ltss')
    ? ref
    : (spousesOf(draft, ref).find((s) => applies(draft, s, 'ltss')) ?? '');

export const saidGaveAway = (draft: Draft, ref: string): boolean =>
  applies(draft, ref, 'ltss') && draft.care[ref]?.gave_away === 'yes';

/** Who can have given something away: whoever that was said of. */
export const giversOf = (draft: Draft): string[] =>
  draft.people.map((p) => p.id).filter((ref) => saidGaveAway(draft, careOf(draft, ref)));

/** Whose monthly costs matter: who asks for care, and the spouse at home. */
export const payersOf = (draft: Draft): string[] =>
  draft.people.map((p) => p.id).filter((ref) => careOf(draft, ref));

/** Of a spouse at home, only the costs of their home. */
export const costTypesOf = (draft: Draft, ref: string): readonly string[] =>
  applies(draft, ref, 'ltss') ? [...HOME_COSTS, HEALTH_INSURANCE, ...SPECIAL_COSTS] : HOME_COSTS;

export const isSpecial = (type: string): boolean =>
  (SPECIAL_COSTS as readonly string[]).includes(type);
export const costWords = (type: string): string =>
  isSpecial(type) ? `apply.care.costs.${type}` : `intake.expenseTypes.${type}`;

/** The rows that go on this person's answers, in the order they are sent. */
export const transfersOf = (draft: Draft, ref: string): Rows['transfers'][] =>
  saidGaveAway(draft, ref) ? draft.transfers.filter((r) => careOf(draft, r.by) === ref) : [];
export const costsOf = (draft: Draft, ref: string): Rows['costs'][] =>
  draft.costs.filter((r) => careOf(draft, r.person) === ref);
