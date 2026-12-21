/**
 * What the Medicaid programs ask about a person in the application for several programs (#42),
 * as rows of the same table as `questions.ts`. The fields are those of each program's own
 * contract (docs/architecture/one-application.md).
 */
import { FINDING_SOURCES } from '../lib/ssiApplications';
import { CITIZENSHIP_STATUSES, type SnapIntakeAges } from '../lib/snapApplications';
import { TAX_ANSWERS } from '../lib/oneApplication';
import { anyoneApplies, applies, asksSnap, isOn, isPregnant, type Draft } from './draft';
import { ageOn, HAS_NUMBER, yesNo, type Question } from './question';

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
    ...when(noncitizen && applying, ask('military_connection', true)),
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
