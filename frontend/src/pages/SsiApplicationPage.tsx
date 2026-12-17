import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { useAuth } from '../auth/useAuth';
import { Button } from '../components/Button';
import { FieldErrors } from '../components/fieldErrors';
import { RadioField, SelectField, TextField, YesNoField } from '../components/fields';
import { Page } from '../components/Page';
import { useFocusRequest } from '../components/useFocusRequest';
import { ApiError } from '../lib/api';
import {
  createApplication,
  FINDING_SOURCES,
  PROGRAMS,
  SSI_FREQUENCIES,
  SSI_INCOME_TYPES,
  type SsiKind,
} from '../lib/ssiApplications';
import { CITIZENSHIP_STATUSES, RESOURCE_TYPES } from '../lib/snapApplications';
import {
  emptyDraft,
  findingId,
  fromIssue,
  medicareId,
  newIncome,
  newResource,
  people,
  personId,
  toRequest,
  validate,
  type FormError,
  type IncomeDraft,
  type PersonDraft,
  type ResourceDraft,
  type SsiDraft,
  type Who,
} from '../ssi/draft';
import { useBeforeUnload } from '../record/useBeforeUnload';

const SUMMARY = 'error-summary';

type Failure = 'signedOut' | 'forbidden' | 'rejected' | 'conflict' | 'unknown';

function failureOf(error: unknown): Failure {
  const status = error instanceof ApiError ? error.status : 0;
  if (status === 401) return 'signedOut';
  if (status === 403) return 'forbidden';
  // The same key with other answers: it was already recorded.
  if (status === 409) return 'conflict';
  // A retry sends the same key, so it cannot record a second application.
  return status >= 400 && status < 500 ? 'rejected' : 'unknown';
}

type Change<T> = (change: Partial<T>) => void;

/** The words of a field, from its id: where an error is, in the summary. */
function useLabelOf() {
  const { t } = useTranslation();
  return (id: string): string => {
    const [section = '', index = '', name = '', more = ''] = id.split('-');
    if (section === 'people') {
      const who = t(`ssi.apply.${index === '0' ? 'applicant' : 'spouse'}.title`);
      const field =
        name === 'medicare'
          ? `msp.apply.fields.medicare.${more}`
          : name === 'findings'
            ? `ead.apply.fields.findings.${more}`
            : `ssi.apply.fields.people.${name}`;
      return `${who}, ${t(field)}`;
    }
    if (section === 'income' || section === 'resources') {
      const row = t(`intake.rows.${section}`, { n: Number(index) + 1 });
      return `${row}, ${t(`ssi.apply.fields.${section}.${name}`)}`;
    }
    return t([`ssi.apply.fields.${section}`, `msp.apply.fields.${section}`]);
  };
}

function ErrorSummary({
  errors,
  failure,
  onFix,
}: {
  errors: FormError[];
  failure: Failure | null;
  onFix: (id: string) => void;
}) {
  const { t } = useTranslation();
  const labelOf = useLabelOf();
  if (!errors.length && !failure) return null;
  return (
    <div
      id={SUMMARY}
      role="alert"
      tabIndex={-1}
      className="mb-6 rounded border-2 border-red-800 p-4"
    >
      <h2 className="mb-2 text-lg font-semibold">
        {t(failure ? `intake.failure.${failure}` : 'intake.errors.title')}
      </h2>
      <ul className="list-disc pl-6">
        {errors.map((e, i) => {
          const text = t(`intake.errors.${e.code}`);
          return (
            <li key={i}>
              {e.id ? (
                <a
                  href={`#${e.id}`}
                  className="text-red-800 underline"
                  onClick={(event) => {
                    event.preventDefault();
                    onFix(e.id as string);
                  }}
                >
                  {labelOf(e.id)}: {text}
                </a>
              ) : (
                text
              )}{' '}
              {e.detail && <span lang="en">{e.detail}</span>}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <fieldset className="mb-8">
      <legend className="mb-4 text-xl font-bold">{title}</legend>
      {children}
    </fieldset>
  );
}

/** Who found the person disabled, and who blind: EAD only. */
function Findings({
  who,
  person,
  set,
}: {
  who: Who;
  person: PersonDraft;
  set: Change<PersonDraft>;
}) {
  const { t } = useTranslation();
  const options = FINDING_SOURCES.map((value) => ({
    value,
    label: t(`ead.apply.findings.sources.${value}`),
  }));
  return (
    <fieldset className="mb-4">
      <legend className="mb-1 font-semibold">{t('ead.apply.findings.title')}</legend>
      <p className="mb-2 text-sm text-slate-700">{t('ead.apply.findings.hint')}</p>
      {(['disabled', 'blind'] as const).map((type) => (
        <SelectField
          key={type}
          id={findingId(who, type)}
          label={t(`ead.apply.fields.findings.${type}`)}
          required={false}
          blank={t('ead.apply.findings.none')}
          value={person[`${type}_by`]}
          onChange={(v) => set({ [`${type}_by`]: v as PersonDraft['disabled_by'] })}
          options={options}
        />
      ))}
    </fieldset>
  );
}

function PersonFields({
  kind,
  who,
  person,
  set,
}: {
  kind: SsiKind;
  who: Who;
  person: PersonDraft;
  set: Change<PersonDraft>;
}) {
  const { t } = useTranslation();
  const id = (name: string) => personId(who, name);
  const label = (name: string) => t(`ssi.apply.fields.people.${name}`);
  return (
    <>
      <TextField
        id={id('given_name')}
        label={label('given_name')}
        value={person.given_name}
        onChange={(v) => set({ given_name: v })}
        maxLength={100}
      />
      <TextField
        id={id('family_name')}
        label={label('family_name')}
        value={person.family_name}
        onChange={(v) => set({ family_name: v })}
        maxLength={100}
      />
      <TextField
        id={id('birth_date')}
        type="date"
        label={label('birth_date')}
        value={person.birth_date}
        onChange={(v) => set({ birth_date: v })}
      />
      <SelectField
        id={id('citizenship_status')}
        label={label('citizenship_status')}
        value={person.citizenship_status}
        onChange={(v) => set({ citizenship_status: v })}
        options={CITIZENSHIP_STATUSES.map((value) => ({
          value,
          label: t(`intake.citizenship.${value}`),
        }))}
      />
      <YesNoField
        id={id('disabled')}
        label={label('disabled')}
        hint={t('intake.people.disabledHint')}
        value={person.disabled}
        onChange={(v) => set({ disabled: v })}
      />
      {kind === 'ead' ? (
        <Findings who={who} person={person} set={set} />
      ) : (
        <Medicare who={who} person={person} set={set} />
      )}
    </>
  );
}

/** Each person's Medicare: MSP only. Every answer may be left open. */
function Medicare({
  who,
  person,
  set,
}: {
  who: Who;
  person: PersonDraft;
  set: Change<PersonDraft>;
}) {
  const { t } = useTranslation();
  const medicare = (name: string) => medicareId(who, name);
  const open = t('msp.apply.openHint');
  return (
    <>
      <RadioField
        id={medicare('part_a')}
        label={t('msp.apply.fields.medicare.part_a')}
        hint={open}
        required={false}
        value={person.part_a}
        onChange={(v) => set({ part_a: v as PersonDraft['part_a'] })}
        options={(['premium_free', 'bought', 'none'] as const).map((value) => ({
          value,
          label: t(`msp.apply.partA.${value}`),
        }))}
      />
      {person.part_a === 'none' && (
        <YesNoField
          id={medicare('may_buy_part_a_after_work')}
          label={t('msp.apply.fields.medicare.may_buy_part_a_after_work')}
          hint={`${t('msp.apply.mayBuyHint')} ${open}`}
          required={false}
          value={person.may_buy_part_a_after_work}
          onChange={(v) => set({ may_buy_part_a_after_work: v })}
        />
      )}
      <YesNoField
        id={medicare('part_b')}
        label={t('msp.apply.fields.medicare.part_b')}
        hint={open}
        required={false}
        value={person.part_b}
        onChange={(v) => set({ part_b: v })}
      />
      {person.part_b === 'yes' && (
        <YesNoField
          id={medicare('part_b_immunosuppressive_only')}
          label={t('msp.apply.fields.medicare.part_b_immunosuppressive_only')}
          hint={open}
          required={false}
          value={person.part_b_immunosuppressive_only}
          onChange={(v) => set({ part_b_immunosuppressive_only: v })}
        />
      )}
    </>
  );
}

function Rows<T extends { key: string }>({
  section,
  rows,
  onAdd,
  onRemove,
  children,
}: {
  section: 'income' | 'resources';
  rows: T[];
  onAdd: () => void;
  onRemove: (index: number) => void;
  children: (row: T, index: number) => ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <>
      {rows.length === 0 && <p className="mb-4">{t(`ssi.apply.${section}.none`)}</p>}
      {rows.map((row, i) => {
        const name = t(`intake.rows.${section}`, { n: i + 1 });
        return (
          <div key={row.key} className="mb-6 border-l-4 border-slate-300 pl-4">
            <h3 className="mb-2 font-semibold">{name}</h3>
            {children(row, i)}
            <Button onClick={() => onRemove(i)}>{t('intake.remove', { row: name })}</Button>
          </div>
        );
      })}
      <Button id={`add-${section}`} onClick={onAdd}>
        {t(`intake.add.${section}`)}
      </Button>
    </>
  );
}

function IncomeFields({
  item,
  i,
  whoOptions,
  set,
}: {
  item: IncomeDraft;
  i: number;
  whoOptions: { value: string; label: string }[];
  set: Change<IncomeDraft>;
}) {
  const { t } = useTranslation();
  const id = (name: string) => `income-${i}-${name}`;
  const label = (name: string) => t(`ssi.apply.fields.income.${name}`);
  const hourly = item.frequency === 'hourly';
  return (
    <>
      <SelectField
        id={id('person')}
        label={label('person')}
        value={item.person}
        onChange={(v) => set({ person: v as Who })}
        options={whoOptions}
      />
      <SelectField
        id={id('type')}
        label={label('type')}
        hint={t('ssi.apply.income.typeHint')}
        value={item.type}
        onChange={(v) => set({ type: v })}
        options={SSI_INCOME_TYPES.map((value) => ({
          value,
          label: t(`intake.incomeTypes.${value}`),
        }))}
      />
      <SelectField
        id={id('frequency')}
        label={label('frequency')}
        value={item.frequency}
        onChange={(v) => set({ frequency: v })}
        options={SSI_FREQUENCIES.map((value) => ({
          value,
          label: t(`intake.frequencies.${value}`),
        }))}
      />
      <TextField
        id={id('amount')}
        label={hourly ? t('intake.fields.income.hourly_rate') : label('amount')}
        hint={t(hourly ? 'intake.income.rateHint' : 'ssi.apply.income.amountHint')}
        value={item.amount}
        onChange={(v) => set({ amount: v })}
        inputMode="decimal"
      />
      {hourly && (
        <TextField
          id={id('hours_per_week')}
          label={label('hours_per_week')}
          hint={t('intake.income.hoursHint')}
          value={item.hours_per_week}
          onChange={(v) => set({ hours_per_week: v })}
          inputMode="decimal"
        />
      )}
      {item.type === 'self_employment' && (
        <TextField
          id={id('business_expenses')}
          label={label('business_expenses')}
          hint={t('ssi.apply.income.businessHint')}
          required={false}
          value={item.business_expenses}
          onChange={(v) => set({ business_expenses: v })}
          inputMode="decimal"
        />
      )}
    </>
  );
}

function ResourceFields({
  item,
  i,
  ownerOptions,
  set,
}: {
  item: ResourceDraft;
  i: number;
  ownerOptions: { value: string; label: string }[];
  set: Change<ResourceDraft>;
}) {
  const { t } = useTranslation();
  const id = (name: string) => `resources-${i}-${name}`;
  const label = (name: string) => t(`ssi.apply.fields.resources.${name}`);
  return (
    <>
      <SelectField
        id={id('owners')}
        label={label('owners')}
        value={item.owner}
        onChange={(v) => set({ owner: v as ResourceDraft['owner'] })}
        options={ownerOptions}
      />
      <SelectField
        id={id('type')}
        label={label('type')}
        value={item.type}
        onChange={(v) => set({ type: v })}
        options={RESOURCE_TYPES.map((value) => ({
          value,
          label: t(`intake.resourceTypes.${value}`),
        }))}
      />
      <TextField
        id={id('value')}
        label={label('value')}
        hint={t('ssi.apply.resources.valueHint')}
        value={item.value}
        onChange={(v) => set({ value: v })}
        inputMode="decimal"
      />
    </>
  );
}

function Form({ kind, onFiled }: { kind: SsiKind; onFiled: (applicationId: string) => void }) {
  const { t } = useTranslation();
  const { user } = useAuth();
  const focus = useFocusRequest();
  const [draft, setDraft] = useState<SsiDraft>(() => emptyDraft(kind));
  const [dirty, setDirty] = useState(false);
  const [errors, setErrors] = useState<FormError[]>([]);
  const [failure, setFailure] = useState<Failure | null>(null);
  const [submitting, setSubmitting] = useState(false);
  useBeforeUnload(dirty);

  const change = (next: Partial<SsiDraft>) => {
    setDraft((d) => ({ ...d, ...next }));
    setDirty(true);
  };
  const setPerson = (who: Who) => (next: Partial<PersonDraft>) =>
    change({ [who]: { ...draft[who], ...next } });
  const setRow =
    <S extends 'income' | 'resources'>(section: S, i: number) =>
    (next: Partial<SsiDraft[S][number]>) =>
      change({ [section]: draft[section].map((row, n) => (n === i ? { ...row, ...next } : row)) });
  const remove = (section: 'income' | 'resources') => (i: number) => {
    change({ [section]: draft[section].filter((_, n) => n !== i) });
    focus(`add-${section}`);
  };
  const add = (section: 'income' | 'resources') => {
    const index = draft[section].length;
    change({ [section]: [...draft[section], section === 'income' ? newIncome() : newResource()] });
    focus(`${section}-${index}-${section === 'income' ? 'person' : 'owners'}`);
  };

  const name = (who: Who) =>
    `${draft[who].given_name} ${draft[who].family_name}`.trim() || t(`ssi.apply.${who}.title`);
  const whoOptions = people(draft).map((who) => ({ value: who, label: name(who) }));
  const ownerOptions = [
    ...whoOptions,
    ...(draft.has_spouse === 'yes'
      ? [{ value: 'both', label: t('ssi.apply.resources.both') }]
      : []),
  ];

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (submitting) return;
    setFailure(null);
    const found = validate(draft);
    setErrors(found);
    if (found.length) return focus(SUMMARY);
    setSubmitting(true);
    try {
      const created = await createApplication(kind, toRequest(draft), user?.access_token ?? '');
      setDirty(false);
      onFiled(created.application_id);
    } catch (error) {
      const issues = error instanceof ApiError ? error.issues : [];
      setFailure(failureOf(error));
      setErrors(issues.map((i) => fromIssue(i, (id) => !!document.getElementById(id))));
      setSubmitting(false);
      focus(SUMMARY);
    }
  }

  return (
    <form noValidate autoComplete="off" onSubmit={(e) => void submit(e)}>
      <ErrorSummary errors={errors} failure={failure} onFix={focus} />
      <FieldErrors.Provider
        value={errors.map((e) => ({ ...e, text: t(`intake.errors.${e.code}`) }))}
      >
        <Section title={t('ssi.apply.application.title')}>
          <TextField
            id="application_date"
            type="date"
            label={t('ssi.apply.fields.application_date')}
            value={draft.application_date}
            onChange={(v) => change({ application_date: v })}
          />
        </Section>
        <Section title={t('ssi.apply.applicant.title')}>
          <PersonFields
            kind={kind}
            who="applicant"
            person={draft.applicant}
            set={setPerson('applicant')}
          />
        </Section>
        <Section title={t('ssi.apply.spouse.title')}>
          <YesNoField
            id="has_spouse"
            label={t('ssi.apply.fields.has_spouse')}
            hint={t('ssi.apply.spouse.hint')}
            value={draft.has_spouse}
            onChange={(v) => change({ has_spouse: v })}
          />
          {draft.has_spouse === 'yes' && (
            <>
              <YesNoField
                id="spouse_applying"
                label={t('ssi.apply.fields.spouse_applying')}
                hint={t('ssi.apply.spouse.applyingHint')}
                value={draft.spouse_applying}
                onChange={(v) => change({ spouse_applying: v })}
              />
              <PersonFields
                kind={kind}
                who="spouse"
                person={draft.spouse}
                set={setPerson('spouse')}
              />
            </>
          )}
        </Section>
        <Section title={t('ssi.apply.income.title')}>
          <p className="mb-4">{t('ssi.apply.income.intro')}</p>
          <Rows
            section="income"
            rows={draft.income}
            onAdd={() => add('income')}
            onRemove={remove('income')}
          >
            {(item, i) => (
              <IncomeFields item={item} i={i} whoOptions={whoOptions} set={setRow('income', i)} />
            )}
          </Rows>
        </Section>
        <Section title={t('ssi.apply.resources.title')}>
          <p className="mb-4">{t('ssi.apply.resources.intro')}</p>
          <Rows
            section="resources"
            rows={draft.resources}
            onAdd={() => add('resources')}
            onRemove={remove('resources')}
          >
            {(item, i) => (
              <ResourceFields
                item={item}
                i={i}
                ownerOptions={ownerOptions}
                set={setRow('resources', i)}
              />
            )}
          </Rows>
        </Section>
        {kind === 'msp' && (
          <Section title={t('msp.apply.extraHelp.title')}>
            <YesNoField
              id="extra_help"
              label={t('msp.apply.fields.extra_help')}
              hint={t('msp.apply.extraHelp.hint')}
              value={draft.extra_help}
              onChange={(v) => change({ extra_help: v })}
            />
            {draft.extra_help === 'yes' && (
              <>
                <TextField
                  id="extra_help_filed_on"
                  type="date"
                  label={t('msp.apply.fields.extra_help_filed_on')}
                  value={draft.extra_help_filed_on}
                  onChange={(v) => change({ extra_help_filed_on: v })}
                />
                <YesNoField
                  id="objected_to_msp_application"
                  label={t('msp.apply.fields.objected_to_msp_application')}
                  hint={`${t('msp.apply.extraHelp.objectedHint')} ${t('msp.apply.openHint')}`}
                  required={false}
                  value={draft.objected}
                  onChange={(v) => change({ objected: v })}
                />
              </>
            )}
          </Section>
        )}
      </FieldErrors.Provider>
      <Button primary type="submit" busy={submitting}>
        {t('intake.submit')}
      </Button>
      <p role="status" className="mt-4">
        {submitting && t('intake.submitting')}
      </p>
    </form>
  );
}

function Submitted({
  kind,
  applicationId,
  mayDecide,
  onReset,
}: {
  kind: SsiKind;
  applicationId: string;
  mayDecide: boolean;
  onReset: () => void;
}) {
  const { t } = useTranslation();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  return (
    <>
      <h2 ref={heading} tabIndex={-1} className="mb-4 text-xl font-bold">
        {t('intake.submitted.title')}
      </h2>
      <p className="mb-4">
        {t('intake.submitted.number')} <strong>{applicationId}</strong>
      </p>
      <p className="mb-4">{t('intake.submitted.next')}</p>
      {mayDecide && (
        <p className="mb-4">
          <Link to={`${PROGRAMS[kind].path}/${applicationId}`} className="underline">
            {t('intake.submitted.decide')}
          </Link>
        </p>
      )}
      <Button onClick={onReset}>{t('intake.submitted.another')}</Button>
    </>
  );
}

/** File an application of the program for a person, and a spouse who lives with them. */
export function SsiApplicationPage({ kind }: { kind: SsiKind }) {
  const { t } = useTranslation();
  const [filed, setFiled] = useState<string | null>(null);
  // A new form each time, so nothing of the last application stays.
  const [form, setForm] = useState(0);
  return (
    <Page title={t(`${kind}.apply.title`)}>
      <Guard
        signedOut={t(`${kind}.apply.signedOut`)}
        permission="person:write"
        noPermission={t('intake.noPermission')}
      >
        {(me) =>
          filed ? (
            <Submitted
              kind={kind}
              applicationId={filed}
              mayDecide={me.permissions.includes('determination:create')}
              onReset={() => {
                setFiled(null);
                setForm((n) => n + 1);
              }}
            />
          ) : (
            <>
              <p className="mb-2">{t('intake.unofficial')}</p>
              <p className="mb-6">{t('ssi.apply.notSaved')}</p>
              <Form key={form} kind={kind} onFiled={setFiled} />
            </>
          )
        }
      </Guard>
    </Page>
  );
}
