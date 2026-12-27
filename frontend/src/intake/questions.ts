/**
 * The questions that version 2 of the contract added (#125), as a table: what is asked, checked,
 * sent and shown for review all follow from it. A question is asked only when its answer can make
 * a difference. "I don't know" is an answer here, and is sent as no answer: it never counts as a no.
 */
import { ETHNICITIES, RACES, type SnapIntakeAges } from '../lib/snapApplications';
import {
  anyoneApplies,
  asksSnap,
  groupsOf,
  isPregnant,
  type Draft,
  type GroupingName,
} from './draft';
import { medicaidQuestions, numberQuestion } from './medicaid';
import { ageOn, HAS_NUMBER, UNKNOWN, yesNo, type Question } from './question';

export { ageOn, HAS_NUMBER, UNKNOWN, type Question };

const work = (name: string, hinted = false): Question =>
  yesNo(
    ['work', name],
    `record.ask.work-status.${name}`,
    hinted ? `record.hints.work-status.${name}` : undefined,
  );
const hours = (name: string): Question => ({
  ...work(name),
  kind: 'hours',
  hint: 'intake.ask.hoursHint',
  optional: true,
});
const school = (name: string, hinted = false): Question =>
  yesNo(
    ['student', name],
    `record.ask.student-status.${name}`,
    hinted ? `record.hints.student-status.${name}` : undefined,
  );
const addressLine = (name: string, kind: Question['kind'] = 'text'): Question => ({
  name,
  kind,
  label: `record.address.${name}`,
  path: ['home', 'address', name],
  optional: name === 'line2',
});

const HOME: Question = {
  name: 'living_arrangement',
  kind: 'choice',
  label: 'intake.ask.home',
  hint: 'intake.ask.homeHint',
  values: ['private_residence', 'homeless'],
  words: 'record.homes',
  path: ['home', 'living_arrangement'],
};
const ADDRESS = [
  addressLine('line1'),
  addressLine('line2'),
  addressLine('city'),
  addressLine('state', 'state'),
  addressLine('zip5', 'zip5'),
];
/** Of the applicant alone, whom FNS-101 counts for the household, and only if they want to say
 * (7 CFR 272.6(g)). */
const ETHNICITY: Question = {
  name: 'ethnicity',
  kind: 'choice',
  label: 'intake.ask.ethnicity',
  hint: 'intake.ask.ethnicityHint',
  values: ETHNICITIES,
  words: 'intake.ethnicities',
  path: ['ethnicity'],
  optional: true,
  knowable: false, // they said it, chose not to, or were not asked
};
const RACE: Question = {
  name: 'race',
  kind: 'several',
  label: 'intake.ask.race',
  hint: 'intake.ask.raceHint',
  values: RACES,
  words: 'intake.races',
  alone: ['declined'],
  path: ['race'],
  optional: true,
};
const SSN: Question = {
  name: 'ssn_status',
  kind: 'choice',
  label: 'intake.ask.ssn',
  hint: 'intake.ask.ssnHint',
  values: [HAS_NUMBER, 'applied', 'good_cause', 'refused'],
  words: 'intake.ssn',
  path: ['ssn_status'],
};
const ENROLLMENT: Question = {
  ...school('enrollment'),
  kind: 'choice',
  values: ['not_enrolled', 'less_than_half_time', 'half_time', 'full_time'],
  words: 'record.enrollments',
};
const LEVEL: Question = {
  ...school('level'),
  kind: 'choice',
  values: ['secondary', 'post_secondary'],
  words: 'record.levels',
  knowable: false, // how much someone studies can't be recorded without it
};

/** The last day of a day's month. Turning 60 by then counts already (7 CFR 271.2). */
const endOfMonth = (on: string) => `${on.slice(0, 8)}31`;

const receives = (draft: Draft, type: string, person?: string) =>
  draft.income.some((i) => i.type === type && (!person || i.person === person));

const pays = (draft: Draft, type: string) => draft.expenses.some((e) => e.type === type);

/** What to ask about the household as a whole. */
export function householdQuestions(draft: Draft, ages: SnapIntakeAges | null): Question[] {
  if (!asksSnap(draft)) return [];
  const monthEnd = endOfMonth(draft.application_date);
  const elderlyOrDisabled = draft.people.some(
    (p) => !ages || p.disabled === 'yes' || ageOn(p.birth_date, monthEnd) >= ages.elderly_from,
  );
  return [
    HOME,
    ...(draft.household.living_arrangement === 'private_residence' ? ADDRESS : []),
    // A bill for heat or air conditioning shows it already; an electric bill may be for either.
    ...(pays(draft, 'electric') && !pays(draft, 'heating_cooling')
      ? [yesNo(['heating_or_cooling_billed'], 'record.ask.heating-or-cooling.billed')]
      : []),
    ...(elderlyOrDisabled
      ? [
          yesNo(
            ['energy_assistance_received'],
            'record.ask.energy-assistance.received',
            'record.hints.energy-assistance.received',
          ),
        ]
      : []),
    // With a grant among the income, the question is whom it covers.
    ...(receives(draft, 'tanf')
      ? []
      : [yesNo(['ri_works'], 'intake.ask.riWorks', 'intake.ask.riWorksHint')]),
    yesNo(['farmworker'], 'record.ask.household.farmworker'),
    ETHNICITY,
    RACE,
  ];
}

/** Whether two people live together and share food, going by the answers about each. */
const sameHousehold = (draft: Draft, a: string, b: string) =>
  (['living_together', 'purchase_and_prepare_together'] as GroupingName[]).every((name) =>
    groupsOf(draft, name).some((group) => group.includes(a) && group.includes(b)),
  );

/** What SNAP asks about one person, and their schooling, which Medicaid asks too. Without the ages of the rules, everyone is asked everything. */
function snapQuestions(draft: Draft, ref: string, ages: SnapIntakeAges | null): Question[] {
  const snap = asksSnap(draft);
  const answers = draft.about[ref] ?? {};
  const age = (id: string) => {
    const birth = draft.people.find((p) => p.id === id)?.birth_date ?? '';
    return ageOn(birth, draft.application_date);
  };
  const within = (range: { start: number; under: number }, id = ref) =>
    age(id) >= range.start && age(id) < range.under;
  const others = draft.people.filter((p) => p.id !== ref && sameHousehold(draft, p.id, ref));

  const earns = draft.income.filter(
    (i) => i.person === ref && ['wages', 'tips', 'self_employment'].includes(i.type),
  );
  const timeLimit =
    snap &&
    (!ages ||
      (within(ages.time_limit) &&
        !others.some((p) => age(p.id) < ages.no_time_limit_with_child_under)));
  const studentAge = !ages || within(ages.student);
  const earnsAsChild = !!ages && earns.length > 0 && age(ref) < ages.student_earnings_under;
  // School decides whether someone of 18 is still a child for Medicaid (210-RICR-30-00-1 §1.3).
  const someonesChild = draft.relationships.some((r) => r.kind === 'parent' && r.b === ref);
  const forMedicaid = anyoneApplies(draft, 'magi') && someonesChild && studentAge;
  const asksSchool = snap ? timeLimit || studentAge || earnsAsChild : forMedicaid;
  const enrolled = !!answers.enrollment && !['not_enrolled', UNKNOWN].includes(answers.enrollment);
  const higher =
    snap &&
    studentAge &&
    ['half_time', 'full_time'].includes(answers.enrollment ?? '') &&
    answers.level === 'post_secondary';
  const childCare = draft.relationships.some(
    (r) =>
      (r.kind === 'parent' || r.kind === 'parental_control') &&
      r.a === ref &&
      (!ages || within(ages.child_care, r.b)),
  );
  const grant = snap && (receives(draft, 'tanf') || draft.household.ri_works === 'yes');

  return [
    ...(snap ? [draft.form === 'one' ? { ...SSN, hint: 'apply.ask.ssnHint' } : SSN] : []),
    ...(draft.form === 'one' ? numberQuestion(draft, ref) : []),
    ...(grant
      ? [
          yesNo(
            ['receives_ri_works'],
            'record.ask.ri-works-coverage.covered',
            'record.hints.ri-works-coverage.covered',
          ),
        ]
      : []),
    ...(asksSchool ? [ENROLLMENT] : []),
    ...(asksSchool && enrolled ? [LEVEL] : []),
    ...(asksSchool && higher
      ? [
          school('work_study'),
          school('on_the_job_training'),
          school('training_program_placement', true),
          ...(childCare ? [school('adequate_child_care')] : []),
        ]
      : []),
    // Pay by the hour says already how many hours are paid, and no pay says that none are.
    ...((timeLimit || higher) && earns.some((i) => i.frequency !== 'hourly')
      ? [{ ...hours('weekly_hours'), hint: 'intake.ask.paidHoursHint' }]
      : []),
    ...(timeLimit ? [hours('unpaid_hours'), hours('program_hours'), work('workfare')] : []),
    ...(timeLimit || higher ? [work('unfit')] : []),
    ...(timeLimit
      ? [
          ...(isPregnant(draft, ref) ? [] : [work('pregnant')]),
          work('cares_for_incapacitated'),
          ...(grant && answers.receives_ri_works === 'yes'
            ? [work('complying_with_ri_works')]
            : []),
          ...(receives(draft, 'unemployment', ref) ? [] : [work('unemployment_claim', true)]),
          work('other_exemption', true),
          work('indian'),
        ]
      : []),
  ];
}

/** What to ask about one person, for every program that asks about them. The application for
 * several programs calls SNAP's `student` `school`. */
export function personQuestions(
  draft: Draft,
  ref: string,
  ages: SnapIntakeAges | null,
): Question[] {
  const asked = snapQuestions(draft, ref, ages);
  if (draft.form === 'snap') return asked;
  return [
    ...asked.map((q) =>
      q.path[0] === 'student' ? { ...q, path: ['school', ...q.path.slice(1)] } : q,
    ),
    ...medicaidQuestions(draft, ref, ages),
  ];
}
