/**
 * What the Medicaid programs ask about a person in the application for several programs (#42),
 * as rows of the same table as `questions.ts`. The fields are those of each program's own
 * contract (docs/architecture/one-application.md).
 */
import { FINDING_SOURCES } from '../lib/ssiApplications';
import { CITIZENSHIP_STATUSES, type SnapIntakeAges } from '../lib/snapApplications';
import { TAX_ANSWERS } from '../lib/oneApplication';
import { anyoneApplies, applies, asksSnap, isOn, isPregnant, type Draft } from './draft';
import { ageOn, chosen, HAS_NUMBER, yesNo, type Question } from './question';

const CITIZENS = ['us_citizen', 'us_national'];
const RESIDENT = 'lawful_permanent_resident';

const NUMBER: Question = {
  name: 'ssn',
  kind: 'ssn',
  label: 'record.ask.ssn.ssn',
  hint: 'apply.ask.numberHint',
  path: ['ssn'],
  optional: true,
};
/** Their Social Security number, unless they said there is none to give. */
export const numberQuestion = (draft: Draft, ref: string): Question[] =>
  !asksSnap(draft) || draft.about[ref]?.ssn_status === HAS_NUMBER ? [NUMBER] : [];

const ask = (name: string, hinted = false) =>
  yesNo([name], `apply.ask.${name}`, hinted ? `apply.ask.${name}Hint` : undefined);
const STATUS_SINCE: Question = {
  ...ask('status_since'),
  kind: 'date',
  label: 'record.ask.immigration-status.granted_on',
  hint: 'apply.ask.openHint',
  optional: true,
};
const PRIOR_STATUS: Question = {
  ...ask('prior_status'),
  kind: 'choice',
  label: 'record.ask.immigration-status.prior_status',
  hint: 'apply.ask.openHint',
  values: CITIZENSHIP_STATUSES.filter((s) => s !== RESIDENT && !CITIZENS.includes(s)),
  words: 'intake.citizenship',
  optional: true,
  knowable: false,
};
const DUE_DATE: Question = {
  name: 'due_date',
  kind: 'dueDate',
  label: 'apply.ask.due_date',
  path: ['pregnancy', 'due_date'],
};
const EXPECTED: Question = {
  name: 'expected',
  kind: 'number',
  label: 'apply.ask.expected',
  values: ['1', '2', '3', '4', '5', '6', '7', '8'],
  path: ['pregnancy', 'expected'],
};
const TAXES: Question = {
  ...ask('taxes', true),
  kind: 'choice',
  values: TAX_ANSWERS,
  words: 'apply.taxes',
};
const medicare = (name: string, hint?: string): Question =>
  yesNo(['medicare', name], `msp.apply.fields.medicare.${name}`, hint);
const PART_A: Question = {
  ...medicare('part_a'),
  kind: 'choice',
  values: ['premium_free', 'bought', 'none'],
  words: 'msp.apply.partA',
};
const finding = (type: 'disabled' | 'blind'): Question => ({
  name: `${type}_by`,
  kind: 'choice',
  label: `ead.apply.fields.findings.${type}`,
  hint: type === 'disabled' ? 'ead.apply.findings.hint' : undefined,
  values: FINDING_SOURCES,
  words: 'ead.apply.findings.sources',
  path: ['findings', type],
  optional: true,
  knowable: false,
  empty: 'ead.apply.findings.none',
});
const EXTRA_HELP: Question = {
  ...yesNo(['extra_help'], 'apply.ask.extra_help', 'msp.apply.extraHelp.hint'),
  unsent: true,
};
const EXTRA_HELP_DATE: Question = {
  name: 'extra_help_filed_on',
  kind: 'date',
  label: 'msp.apply.fields.extra_help_filed_on',
  path: ['extra_help_filed_on'],
};
const OBJECTED = yesNo(
  ['objected_to_msp_application'],
  'apply.ask.objected',
  'msp.apply.extraHelp.objectedHint',
);

export const PHONE_KINDS = ['home', 'cell', 'work', 'other'] as const;
export const ETHNICITIES = [
  'not_hispanic',
  'mexican',
  'puerto_rican',
  'cuban',
  'other_hispanic',
  'declined',
] as const;
/** Said of no Hispanic origin, or by someone who chose not to say, so chosen with no other. */
export const ETHNICITIES_ALONE = ['not_hispanic', 'declined'];
export const RACES = [
  'white',
  'black',
  'american_indian_alaska_native',
  'asian_indian',
  'chinese',
  'filipino',
  'japanese',
  'korean',
  'vietnamese',
  'other_asian',
  'native_hawaiian',
  'guamanian_chamorro',
  'samoan',
  'other_pacific_islander',
  'other',
  'declined',
] as const;
export const RACES_ALONE = ['declined'];
/** Races described in words too (T-MSIS RACE-OTHER). */
export const RACES_DESCRIBED = ['other_asian', 'other_pacific_islander', 'other'];
export const DIFFICULTIES = [
  'hearing',
  'seeing',
  'cognitive',
  'walking',
  'self_care',
  'errands',
] as const;

/** Sex at birth (#51): what a health plan's pay level is set by in the 834 enrollment file. */
export const SEXES_AT_BIRTH = ['female', 'male'] as const;

const VOLUNTARY = 'apply.voluntary.hint';
const PHONE: Question = {
  name: 'phone',
  kind: 'phone',
  label: 'apply.voluntary.phone',
  hint: 'apply.voluntary.phoneHint',
  path: ['phone', 'number'],
  optional: true,
};
const PHONE_KIND: Question = {
  name: 'phone_kind',
  kind: 'choice',
  label: 'apply.voluntary.phone_kind',
  values: PHONE_KINDS,
  words: 'apply.voluntary.phoneKinds',
  path: ['phone', 'kind'],
  knowable: false,
};
const SEX_AT_BIRTH: Question = {
  name: 'sex_at_birth',
  kind: 'choice',
  label: 'apply.voluntary.sex_at_birth',
  hint: 'apply.voluntary.sexAtBirthHint',
  values: SEXES_AT_BIRTH,
  words: 'apply.voluntary.sexesAtBirth',
  path: ['sex_at_birth'],
  optional: true,
  knowable: false,
};
const ETHNICITY: Question = {
  name: 'ethnicity',
  kind: 'many',
  label: 'apply.voluntary.ethnicity',
  hint: VOLUNTARY,
  values: ETHNICITIES,
  words: 'apply.voluntary.ethnicities',
  path: ['race_ethnicity', 'ethnicity'],
  optional: true,
  alone: ETHNICITIES_ALONE,
};
const described = (name: string, label: string): Question => ({
  name,
  kind: 'text',
  label,
  path: ['race_ethnicity', name],
  limit: 25,
});
const RACE: Question = {
  name: 'race',
  kind: 'many',
  label: 'apply.voluntary.race',
  hint: VOLUNTARY,
  values: RACES,
  words: 'apply.voluntary.races',
  path: ['race_ethnicity', 'race'],
  optional: true,
  alone: RACES_ALONE,
};
const INDIAN: Question = {
  ...yesNo(
    ['race_ethnicity', 'american_indian_alaska_native_definition'],
    'apply.voluntary.indian',
    VOLUNTARY,
  ),
  optional: true,
};
const difficulty = (name: string): Question => ({
  ...yesNo(['disability_questions', name], `apply.voluntary.difficulties.${name}`),
  optional: true,
});

/** Ethnicity and race. Of the applicant for SNAP, with what 7 CFR 272.6(g) has the form say. Every
 * form offers "another race", in their own words, though FNS-101 has no line for it: nobody picks a
 * listed one for them (docs/decisions.md). */
function raceQuestions(draft: Draft, ref: string): Question[] {
  const answers = draft.about[ref] ?? {};
  const forSnap = asksSnap(draft) && ref === draft.applicant;
  const told = (question: Question, hint: string) => (forSnap ? { ...question, hint } : question);
  return [
    told(ETHNICITY, 'apply.voluntary.applicantHint'),
    ...(chosen(answers.ethnicity ?? '').includes('other_hispanic')
      ? [described('ethnicity_other', 'apply.voluntary.ethnicity_other')]
      : []),
    told(RACE, 'apply.voluntary.applicantRaceHint'),
    ...(chosen(answers.race ?? '').some((r) => RACES_DESCRIBED.includes(r))
      ? [described('race_other', 'apply.voluntary.race_other')]
      : []),
  ];
}

/** What SNAP's own form asks the applicant, who answers only if they want to. Nobody else is asked:
 * FNS-101 counts one person a household, the one who applies. */
export const applicantQuestions = (draft: Draft, ref: string): Question[] =>
  ref === draft.applicant ? raceQuestions(draft, ref).map((q) => ({ ...q, voluntary: true })) : [];

/** Asked of everyone and answered only if they choose to: how to reach them, their sex at birth
 * for a health plan's enrollment file (#51), and the questions of section 4302 of the Affordable
 * Care Act. Never needed, and never used to decide anything (#50). */
export function voluntaryQuestions(draft: Draft, ref: string): Question[] {
  const answers = draft.about[ref] ?? {};
  const asked: Question[] = [
    PHONE,
    ...(answers.phone?.trim() ? [PHONE_KIND] : []),
    SEX_AT_BIRTH,
    ...raceQuestions(draft, ref),
    INDIAN,
    ...DIFFICULTIES.map(difficulty),
  ];
  return asked.map((q) => ({ ...q, voluntary: true }));
}

/** As in `questions.ts`: asked only when it can make a difference, going by the ages of the SNAP
 * figures. Whoever is younger than its students is a child here too, so is not asked about taxes
 * (unless they have income), caring for a relative, or Medicare. */
export function medicaidQuestions(
  draft: Draft,
  ref: string,
  ages: SnapIntakeAges | null,
): Question[] {
  const answers = draft.about[ref] ?? {};
  const grown = (id: string) => {
    const birth = draft.people.find((p) => p.id === id)?.birth_date ?? '';
    return !ages || ageOn(birth, draft.application_date) >= ages.student.start;
  };
  const others = draft.people.map((p) => p.id).filter((id) => id !== ref);
  const spouses = draft.relationships
    .filter((r) => r.kind === 'spouse' && (r.a === ref || r.b === ref))
    .map((r) => (r.a === ref ? r.b : r.a));

  const status = draft.people.find((p) => p.id === ref)?.citizenship_status ?? '';
  const noncitizen = !['', 'declined', ...CITIZENS].includes(status);
  const applying = asksSnap(draft) || (draft.programs.people[ref] ?? []).length > 0;
  const magi = anyoneApplies(draft, 'magi');
  const asksMagi = applies(draft, ref, 'magi');
  const onMsp = isOn(draft, ref, 'msp');
  const asksMsp = applies(draft, ref, 'msp');
  const income = draft.income.some((i) => i.person === ref);
  const child = draft.relationships.some((r) => r.kind === 'parent' && r.b === ref);

  const when = (asked: boolean, ...questions: Question[]) => (asked ? questions : []);
  return [
    ...when(noncitizen && applying, STATUS_SINCE),
    ...when(noncitizen && applying && status === RESIDENT, PRIOR_STATUS),
    // Only yes or no: the API keeps no "unknown" for it, so "I don't know" would be recorded as
    // "no" and could cost someone the military exception to the five-year bar (8 U.S.C. 1613(b)).
    ...when(noncitizen && applying, { ...ask('military_connection', true), knowable: false }),
    ...when(isPregnant(draft, ref), DUE_DATE, EXPECTED),
    ...when(magi && (grown(ref) || income), TAXES),
    ...when(magi && (grown(ref) || income) && answers.taxes === 'married_filing_jointly', {
      ...ask('files_jointly_with', true),
      kind: 'person',
      values: spouses,
    }),
    ...when(magi && others.length > 0, {
      ...ask('claimed_by', true),
      kind: 'person',
      values: others,
      optional: true,
      empty: 'apply.ask.nobodyHere',
    }),
    ...when(magi && income && (child || !!answers.claimed_by), ask('required_to_file', true)),
    ...when(asksMagi && grown(ref) && others.some((id) => !ages || !grown(id)), {
      ...ask('caretaker_relative', true),
    }),
    ...when(asksMagi, ask('indian_health_eligible')),
    ...when((asksMagi && grown(ref)) || onMsp, PART_A),
    ...when(
      onMsp && answers.part_a === 'none',
      medicare('may_buy_part_a_after_work', 'msp.apply.mayBuyHint'),
    ),
    ...when((asksMagi && grown(ref)) || onMsp, medicare('part_b')),
    ...when(onMsp && answers.part_b === 'yes', medicare('part_b_immunosuppressive_only')),
    ...when(applies(draft, ref, 'ead'), finding('disabled'), finding('blind')),
    ...when(asksMsp, EXTRA_HELP),
    ...when(asksMsp && answers.extra_help === 'yes', EXTRA_HELP_DATE, OBJECTED),
  ];
}
