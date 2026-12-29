/** What a worker records about a person for the T-MSIS Eligible file (#50) and the 834 enrollment
 * files (#51): their Medicare number and sex at birth, where they live and get mail, how to reach them, the voluntary questions of section
 * 4302 of the Affordable Care Act, and enrollment the State runs outside eligibility. Listed for
 * anyone who may read people; recorded and ended by a worker who may record evidence.
 * docs/architecture/tmsis.md, docs/architecture/x12-834.md */
import type { TFunction } from 'i18next';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { useAuth } from '../auth/useAuth';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
import { ManyField, RadioField, SelectField, TextField } from '../components/fields';
import { Loaded } from '../components/Loaded';
import {
  DIFFICULTIES,
  ETHNICITIES,
  ETHNICITIES_ALONE,
  PHONE_KINDS,
  RACES,
  RACES_ALONE,
  RACES_DESCRIBED,
} from '../intake/medicaid';
import { today } from '../intake/draft';
import { ApiError } from '../lib/api';
import { dayBefore, longDate } from '../lib/format';
import { listPlans } from '../lib/managedCarePlans';
import {
  endFact,
  LIVING_ARRANGEMENTS,
  listFacts,
  listResidences,
  MEDICARE_SOURCES,
  RESIDENCE_KINDS,
  recordFact,
  recordMedicareNumber,
  recordResidence,
  recordSexAtBirth,
  SEXES_AT_BIRTH,
  SOURCES,
  type Attributes,
  type FactCode,
  type MedicareSource,
  type PersonFact,
  type ResidenceKind,
  type SexAtBirth as Sex,
  type Source,
} from '../lib/personFacts';

/** A field of a kind of fact: what the form asks and the list shows. */
interface Field {
  name: string;
  /** A `plan` is chosen from the managed care plans set up by a policy administrator. */
  kind: 'text' | 'choice' | 'many' | 'yesNo' | 'codes' | 'plan';
  /** Where the words of its values are. */
  words?: string;
  values?: readonly string[];
  /** Of `many`: the values that can't be chosen with another. */
  alone?: readonly string[];
  required?: boolean;
  max?: number;
  /** Asked only when this holds of what is entered so far. */
  when?: (a: Attributes) => boolean;
}

const has = (name: string, value: string) => (a: Attributes) =>
  Array.isArray(a[name]) && (a[name] as string[]).includes(value);

const PLAN_TYPES = [
  'comprehensive_mco',
  'traditional_pccm',
  'pccm_entity',
  'health_insuring_organization',
  'medical_pihp',
  'medical_pahp',
  'long_term_care_pihp',
  'mental_health_pihp',
  'mental_health_pahp',
  'substance_use_pihp',
  'substance_use_pahp',
  'mental_health_substance_use_pihp',
  'mental_health_substance_use_pahp',
  'dental_pahp',
  'transportation_pahp',
  'disease_management_pahp',
  'pace',
  'pharmacy_pahp',
  'ltss_mental_health_pihp',
  'other',
  'accountable_care_organization',
  'integrated_care_for_dual_eligibles',
];
const CHRONIC = [
  'mental_health',
  'substance_use',
  'asthma',
  'diabetes',
  'heart_disease',
  'overweight',
  'hiv_aids',
  'other',
];
const HCBS = [
  'aged',
  'physical_disability',
  'intellectual_disability',
  'autism',
  'developmental_disability',
  'mental_illness',
  'brain_injury',
  'hiv_aids',
  'medically_fragile',
  'other_disability',
];
const MFP_ENDED = [
  'completed_365_days',
  'suspended_eligibility',
  'reinstitutionalized',
  'died',
  'moved',
  'no_longer_needed',
  'other',
];
const REINSTITUTIONALIZED = [
  'hospitalization_then_rehabilitation',
  'cognitive_decline',
  'health_decline',
  'mental_health_decline',
  'lost_housing',
  'lost_caregiver',
  'requested',
  'lacked_community_services',
];
const VALUES = 'person.tmsis.values';

const FIELDS: Record<FactCode, Field[]> = {
  phone: [
    { name: 'number', kind: 'text', required: true, max: 14 },
    {
      name: 'kind',
      kind: 'choice',
      values: PHONE_KINDS,
      words: 'apply.voluntary.phoneKinds',
      required: true,
    },
  ],
  race_ethnicity: [
    {
      name: 'asked_by',
      kind: 'many',
      values: ['medicaid', 'snap'],
      words: 'person.tmsis.values.asked_by',
      required: true,
    },
    {
      name: 'ethnicity',
      kind: 'many',
      values: ETHNICITIES,
      words: 'apply.voluntary.ethnicities',
      alone: ETHNICITIES_ALONE,
    },
    {
      name: 'ethnicity_other',
      kind: 'text',
      max: 25,
      required: true,
      when: has('ethnicity', 'other_hispanic'),
    },
    {
      name: 'race',
      kind: 'many',
      values: RACES,
      words: 'apply.voluntary.races',
      alone: RACES_ALONE,
    },
    {
      name: 'race_other',
      kind: 'text',
      max: 25,
      required: true,
      when: (a) => RACES_DESCRIBED.some((r) => has('race', r)(a)),
    },
    { name: 'american_indian_alaska_native_definition', kind: 'yesNo' },
  ],
  functional_disability: DIFFICULTIES.map((name) => ({ name, kind: 'yesNo' as const })),
  rhp_category: [
    {
      name: 'category',
      kind: 'choice',
      values: ['intellectual_disability', 'serious_mental_illness', 'other'],
      words: `${VALUES}.rhp_category`,
      required: true,
    },
  ],
  managed_care_enrollment: [
    { name: 'plan_id', kind: 'plan', required: true },
    {
      name: 'plan_type',
      kind: 'choice',
      values: PLAN_TYPES,
      words: `${VALUES}.plan_type`,
      required: true,
    },
  ],
  health_home: [
    { name: 'spa_name', kind: 'text', required: true, max: 100 },
    { name: 'entity_name', kind: 'text', required: true, max: 100 },
    { name: 'provider_number', kind: 'text', max: 30 },
    {
      name: 'conditions',
      kind: 'many',
      values: CHRONIC,
      words: `${VALUES}.chronic`,
      required: true,
    },
    {
      name: 'other_condition',
      kind: 'text',
      max: 50,
      required: true,
      when: has('conditions', 'other'),
    },
  ],
  pharmacy_lock_in: [
    { name: 'provider_number', kind: 'text', required: true, max: 30 },
    { name: 'provider_type', kind: 'text', required: true, max: 2 },
    { name: 'services', kind: 'codes' },
  ],
  money_follows_the_person: [
    { name: 'lives_with_family', kind: 'yesNo', required: true },
    {
      name: 'institution',
      kind: 'choice',
      values: ['nursing_facility', 'icf_iid', 'imd', 'hospital', 'other'],
      words: `${VALUES}.institution`,
      required: true,
    },
    {
      name: 'residence',
      kind: 'choice',
      values: [
        'home_owned_by_participant',
        'home_owned_by_family',
        'apartment',
        'assisted_living_apartment',
        'group_home',
      ],
      words: `${VALUES}.residence`,
      required: true,
    },
  ],
  demonstration_1115a: [{ name: 'model_name', kind: 'text', required: true, max: 100 }],
  hcbs_condition: [
    { name: 'conditions', kind: 'many', values: HCBS, words: `${VALUES}.hcbs`, required: true },
  ],
};
/** Said only when Money Follows the Person ends. */
const MFP_END: Field[] = [
  {
    name: 'ended_reason',
    kind: 'choice',
    values: MFP_ENDED,
    words: `${VALUES}.ended_reason`,
    required: true,
  },
  {
    name: 'reinstitutionalized_reason',
    kind: 'choice',
    values: REINSTITUTIONALIZED,
    words: `${VALUES}.reinstitutionalized_reason`,
    when: (a) => a.ended_reason === 'reinstitutionalized',
  },
];
/** Answers people give about themselves: nobody has to, and only one holds at a time. */
const VOLUNTARY: FactCode[] = ['race_ethnicity', 'functional_disability'];
/** Only one holds at a time, so a new answer replaces the one before it and has no last day. */
const ONGOING: FactCode[] = ['phone', 'race_ethnicity', 'functional_disability', 'rhp_category'];

const PROBLEMS = [
  'invalid',
  'not_a_cms_code',
  'dates_out_of_order',
  'ends_with_its_end',
  'why_it_ended',
  'who_asked',
  'address_invalid',
];

/** Why something could not be recorded: the keys of the words that say so. */
function problemsOf(error: unknown): string[] {
  if (!(error instanceof ApiError)) return ['error'];
  if (error.status === 401) return ['signedOut'];
  if (error.status === 403) return ['forbidden'];
  if (error.status === 404) return ['notFound'];
  if (error.status === 409) return ['conflict'];
  if (error.status !== 422) return ['error'];
  const found = error.issues.map((i) => (PROBLEMS.includes(i.type) ? i.type : 'invalid'));
  return found.length ? [...new Set(found)] : ['invalid'];
}

function Problems({ keys }: { keys: string[] }) {
  const { t } = useTranslation();
  if (keys.length === 0) return null;
  return (
    <div role="alert" className="mt-2 border-l-8 border-red-800 bg-red-50 p-4">
      {keys.map((key) => (
        <p key={key}>{t(`person.tmsis.problem.${key}`)}</p>
      ))}
    </div>
  );
}

function useToken() {
  const { user } = useAuth();
  return user?.access_token as string;
}

function useDate() {
  const { i18n } = useTranslation();
  return (iso: string) => longDate(iso, i18n.language);
}

function SourceField({
  id,
  value,
  onChange,
}: {
  id: string;
  value: string;
  onChange: (v: string) => void;
}) {
  const { t } = useTranslation();
  return (
    <SelectField
      id={id}
      label={t('person.tmsis.source')}
      value={value}
      onChange={onChange}
      options={SOURCES.map((v) => ({ value: v, label: t(`person.tmsis.sources.${v}`) }))}
    />
  );
}

// -- the Medicare number ----------------------------------------------------------------------

export function MedicareNumber({ personId }: { personId: string }) {
  const { t } = useTranslation();
  const token = useToken();
  const [number, setNumber] = useState('');
  const [source, setSource] = useState('');
  const [saving, setSaving] = useState(false);
  const [done, setDone] = useState<{ changed: boolean; verified: boolean } | null>(null);
  const [problems, setProblems] = useState<string[]>([]);
  async function save() {
    const typed = number.replace(/[\s-]/g, '').toUpperCase();
    if (!typed || !source) {
      setProblems(['incomplete']);
      return;
    }
    setSaving(true);
    setProblems([]);
    setDone(null);
    try {
      const body = { number: typed, source: source as MedicareSource };
      setDone(await recordMedicareNumber(personId, body, token));
      setNumber(''); // never shown again
    } catch (error) {
      if (error instanceof ApiError && error.status === 422)
        setProblems(['medicare_number_invalid']);
      else if (error instanceof ApiError && error.status === 409)
        setProblems(['medicare_number_in_use']);
      else setProblems(problemsOf(error));
    } finally {
      setSaving(false);
    }
  }
  return (
    <fieldset className="mb-4 rounded border border-slate-400 p-4">
      <legend className="px-1 text-lg font-semibold">{t('person.tmsis.medicare.title')}</legend>
      <p className="mb-2">{t('person.tmsis.medicare.intro')}</p>
      <TextField
        id="medicare-number"
        label={t('person.tmsis.medicare.number')}
        hint={t('person.tmsis.medicare.hint')}
        value={number}
        maxLength={13}
        onChange={setNumber}
      />
      <SelectField
        id="medicare-source"
        label={t('person.tmsis.source')}
        value={source}
        onChange={setSource}
        options={MEDICARE_SOURCES.map((v) => ({
          value: v,
          label: t(`person.tmsis.medicare.sources.${v}`),
        }))}
      />
      <Button primary busy={saving} onClick={() => void save()}>
        {t('person.tmsis.medicare.save')}
      </Button>
      {done && (
        <p role="status" className="mt-2">
          {t(done.changed ? 'person.tmsis.medicare.recorded' : 'person.tmsis.medicare.unchanged')}{' '}
          {t(done.verified ? 'person.tmsis.medicare.verified' : 'person.tmsis.medicare.unverified')}
        </p>
      )}
      <Problems keys={problems} />
    </fieldset>
  );
}

// -- sex at birth -----------------------------------------------------------------------------

/** Recorded, never shown back, like the Medicare number: a health plan's pay level is set by it in
 * the 834 file (#51). */
export function SexAtBirth({ personId }: { personId: string }) {
  const { t } = useTranslation();
  const token = useToken();
  const [sex, setSex] = useState('');
  const [source, setSource] = useState('');
  const [saving, setSaving] = useState(false);
  const [done, setDone] = useState(false);
  const [problems, setProblems] = useState<string[]>([]);
  async function save() {
    if (!sex || !source) {
      setProblems(['incomplete']);
      return;
    }
    setSaving(true);
    setProblems([]);
    setDone(false);
    try {
      await recordSexAtBirth(
        personId,
        { sex_at_birth: sex as Sex, source: source as Source },
        token,
      );
      setDone(true);
      setSex(''); // never shown again
    } catch (error) {
      setProblems(problemsOf(error));
    } finally {
      setSaving(false);
    }
  }
  return (
    <fieldset className="mb-4 rounded border border-slate-400 p-4">
      <legend className="px-1 text-lg font-semibold">{t('person.tmsis.sexAtBirth.title')}</legend>
      <p className="mb-2">{t('person.tmsis.sexAtBirth.intro')}</p>
      <SelectField
        id="sex-at-birth"
        label={t('person.tmsis.sexAtBirth.sex')}
        value={sex}
        onChange={setSex}
        options={SEXES_AT_BIRTH.map((v) => ({
          value: v,
          label: t(`person.tmsis.sexAtBirth.values.${v}`),
        }))}
      />
      <SourceField id="sex-at-birth-source" value={source} onChange={setSource} />
      <Button primary busy={saving} onClick={() => void save()}>
        {t('person.tmsis.sexAtBirth.save')}
      </Button>
      {done && (
        <p role="status" className="mt-2">
          {t('person.tmsis.sexAtBirth.recorded')}
        </p>
      )}
      <Problems keys={problems} />
    </fieldset>
  );
}

// -- addresses --------------------------------------------------------------------------------

const ADDRESS_LINES = ['line1', 'line2', 'city', 'state', 'zip5', 'zip4'] as const;
type Lines = Record<(typeof ADDRESS_LINES)[number], string>;
const NO_LINES: Lines = { line1: '', line2: '', city: '', state: '', zip5: '', zip4: '' };

function ResidenceForm({ personId, onDone }: { personId: string; onDone: () => void }) {
  const { t } = useTranslation();
  const token = useToken();
  const [kind, setKind] = useState('');
  const [living, setLiving] = useState('');
  const [lines, setLines] = useState<Lines>(NO_LINES);
  const [from, setFrom] = useState(today());
  const [source, setSource] = useState('');
  const [saving, setSaving] = useState(false);
  const [problems, setProblems] = useState<string[]>([]);
  const homeless = kind === 'home' && living === 'homeless';
  async function save() {
    const given = Object.fromEntries(ADDRESS_LINES.map((n) => [n, lines[n].trim()])) as Lines;
    const whole = given.line1 && given.city && given.state && given.zip5;
    if (!kind || !living || !from || !source || (!homeless && !whole)) {
      setProblems(['incomplete']);
      return;
    }
    const address = whole
      ? {
          line1: given.line1,
          city: given.city,
          state: given.state.toUpperCase(),
          zip5: given.zip5,
          ...(given.line2 && { line2: given.line2 }),
          ...(given.zip4 && { zip4: given.zip4 }),
        }
      : null;
    setSaving(true);
    setProblems([]);
    try {
      await recordResidence(
        personId,
        {
          kind: kind as ResidenceKind,
          living_arrangement: living,
          address,
          valid_from: from,
          source: source as Source,
        },
        token,
      );
      onDone();
    } catch (error) {
      setProblems(problemsOf(error));
    } finally {
      setSaving(false);
    }
  }
  return (
    <fieldset className="mt-2 rounded border border-slate-400 p-4">
      <legend className="px-1 font-semibold">{t('person.tmsis.residences.add')}</legend>
      <SelectField
        id="residence-kind"
        label={t('person.tmsis.residences.kind')}
        value={kind}
        onChange={setKind}
        options={RESIDENCE_KINDS.map((v) => ({
          value: v,
          label: t(`person.tmsis.residences.kinds.${v}`),
        }))}
      />
      <SelectField
        id="residence-living"
        label={t('person.tmsis.residences.living')}
        value={living}
        onChange={setLiving}
        options={LIVING_ARRANGEMENTS.map((v) => ({
          value: v,
          label: t(`person.tmsis.residences.livings.${v}`),
        }))}
      />
      {ADDRESS_LINES.map((name) => (
        <TextField
          key={name}
          id={`residence-${name}`}
          label={t(`person.tmsis.residences.lines.${name}`)}
          value={lines[name]}
          required={!homeless && !['line2', 'zip4'].includes(name)}
          maxLength={{ line1: 100, line2: 100, city: 60, state: 2, zip5: 5, zip4: 4 }[name]}
          inputMode={name === 'zip5' || name === 'zip4' ? 'numeric' : undefined}
          onChange={(value) => setLines({ ...lines, [name]: value })}
        />
      ))}
      <TextField
        id="residence-from"
        type="date"
        label={t('person.tmsis.from')}
        value={from}
        onChange={setFrom}
      />
      <SourceField id="residence-source" value={source} onChange={setSource} />
      <Button primary busy={saving} onClick={() => void save()}>
        {t('person.tmsis.residences.save')}
      </Button>
      <Problems keys={problems} />
    </fieldset>
  );
}

export function Residences({ personId, canRecord }: { personId: string; canRecord: boolean }) {
  const { t } = useTranslation();
  const date = useDate();
  const [adding, setAdding] = useState(false);
  const query = usePrivateQuery(['residences', personId], (token) =>
    listResidences(personId, token),
  );
  return (
    <section className="mb-4">
      <h3 className="mb-1 text-lg font-semibold">{t('person.tmsis.residences.title')}</h3>
      <Loaded
        query={query}
        loading={t('person.tmsis.loading')}
        problem={() => t('person.tmsis.error')}
      >
        {({ residences }) => (
          <>
            {residences.length === 0 && <p>{t('person.tmsis.residences.none')}</p>}
            <ul className="list-disc pl-6">
              {residences.map((r) => (
                <li key={r.id}>
                  {t(`person.tmsis.residences.kinds.${r.kind}`)}:{' '}
                  {r.address
                    ? [
                        r.address.line1,
                        r.address.line2,
                        r.address.city,
                        `${r.address.state} ${r.address.zip5}`,
                      ]
                        .filter(Boolean)
                        .join(', ')
                    : t('person.tmsis.residences.noAddress')}{' '}
                  ({t(`person.tmsis.residences.livings.${r.living_arrangement}`)}){' '}
                  {period(t, date, r.valid_from, r.valid_to)}
                </li>
              ))}
            </ul>
            {canRecord &&
              (adding ? (
                <ResidenceForm
                  personId={personId}
                  onDone={() => {
                    setAdding(false);
                    void query.refetch();
                  }}
                />
              ) : (
                <Button onClick={() => setAdding(true)}>{t('person.tmsis.residences.add')}</Button>
              ))}
          </>
        )}
      </Loaded>
    </section>
  );
}

function period(
  t: TFunction,
  date: (iso: string) => string,
  from: string | null,
  to: string | null,
) {
  if (!from) return '';
  return t(to ? 'person.tmsis.period' : 'person.tmsis.open', {
    from: date(from),
    to: to ? date(dayBefore(to)) : '',
  });
}

// -- facts ------------------------------------------------------------------------------------

/** What a field's answer says in words. */
function useShown() {
  const { t } = useTranslation();
  return (field: Field, value: Attributes[string] | undefined) => {
    if (value === undefined || value === '' || (Array.isArray(value) && value.length === 0))
      return null;
    if (field.kind === 'yesNo') return t(value ? 'intake.yes' : 'intake.no');
    if (Array.isArray(value))
      return value.map((v) => (field.words ? t(`${field.words}.${v}`) : v)).join('; ');
    if (field.kind === 'choice' && field.words) return t(`${field.words}.${String(value)}`);
    return String(value);
  };
}

/** A managed care plan, chosen from those a policy administrator set up: never typed. */
function PlanField({
  id,
  label: text,
  value,
  onChange,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  required?: boolean;
}) {
  const { t } = useTranslation();
  const query = usePrivateQuery(['managed-care-plans'], listPlans);
  return (
    <Loaded
      query={query}
      loading={t('person.tmsis.loading')}
      problem={() => t('person.tmsis.error')}
    >
      {({ plans }) =>
        plans.length === 0 ? (
          <p className="mb-4">{t('person.tmsis.noPlans')}</p>
        ) : (
          <SelectField
            id={id}
            label={text}
            value={value}
            onChange={onChange}
            options={plans.map((p) => ({ value: p.plan_id, label: `${p.plan_id}: ${p.name}` }))}
          />
        )
      }
    </Loaded>
  );
}

const label = (code: FactCode, field: Field) =>
  code === 'functional_disability'
    ? `apply.voluntary.difficulties.${field.name}`
    : `person.tmsis.fields.${code}.${field.name}`;

/** The answers as form text: lists and yes/no kept as the form holds them. */
type Typed = Record<string, string>;

function FactFields({
  code,
  fields,
  typed,
  onChange,
  prefix,
}: {
  code: FactCode;
  fields: Field[];
  typed: Typed;
  onChange: (typed: Typed) => void;
  prefix: string;
}) {
  const { t } = useTranslation();
  const attributes = toAttributes(fields, typed);
  return fields
    .filter((f) => !f.when || f.when(attributes))
    .map((f) => {
      const id = `${prefix}-${f.name}`;
      const common = {
        id,
        label: t(label(code, f)),
        value: typed[f.name] ?? '',
        onChange: (value: string) => onChange({ ...typed, [f.name]: value }),
        required: !!f.required,
      };
      const options = (f.values ?? []).map((value) => ({
        value,
        label: t(`${f.words}.${value}`), // every field with choices has its words
      }));
      if (f.kind === 'choice') return <SelectField key={f.name} {...common} options={options} />;
      if (f.kind === 'plan') return <PlanField key={f.name} {...common} />;
      if (f.kind === 'yesNo')
        return (
          <RadioField
            key={f.name}
            {...common}
            options={['yes', 'no'].map((v) => ({ value: v, label: t(`intake.${v}`) }))}
          />
        );
      if (f.kind === 'many')
        return (
          <ManyField
            key={f.name}
            id={id}
            label={common.label}
            values={(typed[f.name] ?? '').split(',').filter(Boolean)}
            onChange={(values) => onChange({ ...typed, [f.name]: values.join(',') })}
            options={options}
            alone={f.alone}
          />
        );
      return (
        <TextField
          key={f.name}
          {...common}
          hint={f.kind === 'codes' ? t('person.tmsis.codesHint') : undefined}
          maxLength={f.kind === 'codes' ? 80 : f.max}
        />
      );
    });
}

/** What the form holds, as the contract takes it: nothing for what was left empty. */
function toAttributes(fields: Field[], typed: Typed): Attributes {
  const out: Attributes = {};
  for (const f of fields) {
    const text = (typed[f.name] ?? '').trim();
    if (!text) continue;
    if (f.kind === 'yesNo') out[f.name] = text === 'yes';
    else if (f.kind === 'many') out[f.name] = text.split(',').filter(Boolean);
    else if (f.kind === 'codes') out[f.name] = text.split(/[\s,]+/).filter(Boolean);
    else out[f.name] = f.name === 'number' ? text.replace(/\D/g, '') : text;
  }
  return out;
}

/** Whether every field asked that must be answered is. */
const complete = (fields: Field[], typed: Typed) => {
  const attributes = toAttributes(fields, typed);
  return fields
    .filter((f) => f.required && (!f.when || f.when(attributes)))
    .every((f) => attributes[f.name] !== undefined);
};

function FactForm({
  personId,
  code,
  onDone,
}: {
  personId: string;
  code: FactCode;
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const token = useToken();
  const fields = FIELDS[code];
  const [typed, setTyped] = useState<Typed>({});
  const [from, setFrom] = useState(today());
  const [to, setTo] = useState('');
  const [source, setSource] = useState('');
  const [saving, setSaving] = useState(false);
  const [problems, setProblems] = useState<string[]>([]);
  const prefix = `fact-${code}`;
  async function save() {
    const attributes = toAttributes(fields, typed);
    const asked = fields.filter((f) => !f.when || f.when(attributes)).map((f) => f.name);
    const sent = Object.fromEntries(Object.entries(attributes).filter(([k]) => asked.includes(k)));
    const said = Object.keys(sent).filter((name) => name !== 'asked_by'); // who asked is no answer
    if (!complete(fields, typed) || !from || !source || said.length === 0) {
      setProblems(['incomplete']);
      return;
    }
    setSaving(true);
    setProblems([]);
    try {
      await recordFact(
        personId,
        code,
        {
          attributes: sent,
          valid_from: from,
          ...(to && { valid_to: to }),
          source: source as Source,
        },
        token,
      );
      onDone();
    } catch (error) {
      setProblems(problemsOf(error));
    } finally {
      setSaving(false);
    }
  }
  return (
    <fieldset className="mt-2 rounded border border-slate-400 p-4">
      <legend className="px-1 font-semibold">{t(`person.tmsis.kinds.${code}.add`)}</legend>
      {VOLUNTARY.includes(code) && <p className="mb-2">{t('apply.voluntary.hint')}</p>}
      {code === 'race_ethnicity' && <p className="mb-2">{t('person.tmsis.raceIntro')}</p>}
      <FactFields code={code} fields={fields} typed={typed} onChange={setTyped} prefix={prefix} />
      <TextField
        id={`${prefix}-from`}
        type="date"
        label={t('person.tmsis.from')}
        value={from}
        onChange={setFrom}
      />
      {code !== 'money_follows_the_person' && !ONGOING.includes(code) && (
        <TextField
          id={`${prefix}-to`}
          type="date"
          label={t('person.tmsis.to')}
          hint={t('person.tmsis.toHint')}
          value={to}
          required={false}
          onChange={setTo}
        />
      )}
      <SourceField id={`${prefix}-source`} value={source} onChange={setSource} />
      <Button primary busy={saving} onClick={() => void save()}>
        {t('person.tmsis.save')}
      </Button>
      <Problems keys={problems} />
    </fieldset>
  );
}

function EndFact({
  personId,
  code,
  fact,
  onDone,
}: {
  personId: string;
  code: FactCode;
  fact: PersonFact;
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const token = useToken();
  const [on, setOn] = useState(today());
  const [typed, setTyped] = useState<Typed>({});
  const [saving, setSaving] = useState(false);
  const [problems, setProblems] = useState<string[]>([]);
  const mfp = code === 'money_follows_the_person';
  const prefix = `end-${fact.lineage_id}`;
  async function end() {
    if (!on || (mfp && !complete(MFP_END, typed))) {
      setProblems(['incomplete']);
      return;
    }
    const attributes = mfp ? toAttributes(MFP_END, typed) : undefined;
    if (attributes && attributes.ended_reason !== 'reinstitutionalized')
      delete attributes.reinstitutionalized_reason;
    setSaving(true);
    setProblems([]);
    try {
      await endFact(
        personId,
        code,
        fact.lineage_id,
        { ended_on: on, ...(attributes && { attributes }) },
        token,
      );
      onDone();
    } catch (error) {
      setProblems(problemsOf(error));
    } finally {
      setSaving(false);
    }
  }
  return (
    <div className="mt-2">
      {mfp && (
        <FactFields
          code={code}
          fields={MFP_END}
          typed={typed}
          onChange={setTyped}
          prefix={prefix}
        />
      )}
      <div className="flex flex-wrap items-end gap-3">
        <TextField
          id={`${prefix}-on`}
          type="date"
          label={t('person.tmsis.endedOn')}
          value={on}
          onChange={setOn}
        />
        <Button busy={saving} onClick={() => void end()}>
          {t('person.tmsis.end')}
        </Button>
      </div>
      <Problems keys={problems} />
    </div>
  );
}

function Facts({
  personId,
  code,
  canRecord,
}: {
  personId: string;
  code: FactCode;
  canRecord: boolean;
}) {
  const { t } = useTranslation();
  const date = useDate();
  const shown = useShown();
  const [adding, setAdding] = useState(false);
  const query = usePrivateQuery(['person-facts', personId, code], (token) =>
    listFacts(personId, code, token),
  );
  const refresh = () => void query.refetch();
  const fields = code === 'money_follows_the_person' ? [...FIELDS[code], ...MFP_END] : FIELDS[code];
  return (
    <section className="mb-4">
      <h3 className="mb-1 text-lg font-semibold">{t(`person.tmsis.kinds.${code}.title`)}</h3>
      <Loaded
        query={query}
        loading={t('person.tmsis.loading')}
        problem={() => t('person.tmsis.error')}
      >
        {({ facts }) => (
          <>
            {facts.length === 0 && <p>{t('person.tmsis.none')}</p>}
            <ul className="list-disc pl-6">
              {facts.map((f) => (
                <li key={`${f.lineage_id} ${f.valid_from}`} className="mb-2">
                  <p>
                    {fields
                      .map((field) => {
                        const said = shown(field, f.attributes[field.name]);
                        return said === null ? null : `${t(label(code, field))} ${said}`;
                      })
                      .filter(Boolean)
                      .join(' · ')}
                  </p>
                  <p>{period(t, date, f.valid_from, f.valid_to)}</p>
                  {canRecord && !f.valid_to && (
                    <EndFact personId={personId} code={code} fact={f} onDone={refresh} />
                  )}
                </li>
              ))}
            </ul>
            {canRecord &&
              (adding ? (
                <FactForm
                  personId={personId}
                  code={code}
                  onDone={() => {
                    setAdding(false);
                    refresh();
                  }}
                />
              ) : (
                <Button onClick={() => setAdding(true)}>
                  {t(`person.tmsis.kinds.${code}.add`)}
                </Button>
              ))}
          </>
        )}
      </Loaded>
    </section>
  );
}

const ABOUT: FactCode[] = ['phone', 'race_ethnicity', 'functional_disability'];
const ENROLLMENT: FactCode[] = [
  'managed_care_enrollment',
  'rhp_category',
  'health_home',
  'pharmacy_lock_in',
  'money_follows_the_person',
  'demonstration_1115a',
  'hcbs_condition',
];

/** The whole section of the person's page. */
export function TmsisRecords({ personId, canRecord }: { personId: string; canRecord: boolean }) {
  const { t } = useTranslation();
  return (
    <>
      {canRecord && <MedicareNumber personId={personId} />}
      {canRecord && <SexAtBirth personId={personId} />}
      <Residences personId={personId} canRecord={canRecord} />
      {ABOUT.map((code) => (
        <Facts key={code} personId={personId} code={code} canRecord={canRecord} />
      ))}
      <h3 className="mb-1 text-lg font-semibold">{t('person.tmsis.enrollment')}</h3>
      <p className="mb-2">{t('person.tmsis.enrollmentIntro')}</p>
      {ENROLLMENT.map((code) => (
        <Facts key={code} personId={personId} code={code} canRecord={canRecord} />
      ))}
    </>
  );
}
