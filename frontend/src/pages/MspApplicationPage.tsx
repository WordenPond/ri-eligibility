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
import { createMspApplication, MSP_FREQUENCIES, MSP_INCOME_TYPES } from '../lib/mspApplications';
import { CITIZENSHIP_STATUSES, RESOURCE_TYPES } from '../lib/snapApplications';
import {
  emptyDraft,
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
  type MspDraft,
  type PersonDraft,
  type ResourceDraft,
  type Who,
} from '../msp/draft';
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
      const who = t(`msp.apply.${index === '0' ? 'applicant' : 'spouse'}.title`);
      const field = name === 'medicare' ? `medicare.${more}` : `people.${name}`;
      return `${who}, ${t(`msp.apply.fields.${field}`)}`;
    }
    if (section === 'income' || section === 'resources') {
      const row = t(`intake.rows.${section}`, { n: Number(index) + 1 });
      return `${row}, ${t(`msp.apply.fields.${section}.${name}`)}`;
    }
    return t(`msp.apply.fields.${section}`);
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

function PersonFields({
  who,
  person,
  set,
}: {
  who: Who;
  person: PersonDraft;
  set: Change<PersonDraft>;
}) {
  const { t } = useTranslation();
  const id = (name: string) => personId(who, name);
  const medicare = (name: string) => medicareId(who, name);
  const label = (name: string) => t(`msp.apply.fields.people.${name}`);
  const open = t('msp.apply.openHint');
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
        hint={t('msp.apply.disabledHint')}
        value={person.disabled}
        onChange={(v) => set({ disabled: v })}
      />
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
      {rows.length === 0 && <p className="mb-4">{t(`msp.apply.${section}.none`)}</p>}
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
  const label = (name: string) => t(`msp.apply.fields.income.${name}`);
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
        hint={t('msp.apply.income.typeHint')}
        value={item.type}
        onChange={(v) => set({ type: v })}
        options={MSP_INCOME_TYPES.map((value) => ({
          value,
          label: t(`intake.incomeTypes.${value}`),
        }))}
      />
      <SelectField
        id={id('frequency')}
        label={label('frequency')}
        value={item.frequency}
        onChange={(v) => set({ frequency: v })}
        options={MSP_FREQUENCIES.map((value) => ({
          value,
          label: t(`intake.frequencies.${value}`),
        }))}
      />
      <TextField
        id={id('amount')}
        label={hourly ? t('intake.fields.income.hourly_rate') : label('amount')}
        hint={t(hourly ? 'intake.income.rateHint' : 'msp.apply.income.amountHint')}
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
          hint={t('msp.apply.income.businessHint')}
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
  const label = (name: string) => t(`msp.apply.fields.resources.${name}`);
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
        hint={t('msp.apply.resources.valueHint')}
        value={item.value}
        onChange={(v) => set({ value: v })}
        inputMode="decimal"
      />
    </>
  );
}

function Form({ onFiled }: { onFiled: (applicationId: string) => void }) {
  const { t } = useTranslation();
  const { user } = useAuth();
  const focus = useFocusRequest();
  const [draft, setDraft] = useState<MspDraft>(() => emptyDraft());
  const [dirty, setDirty] = useState(false);
  const [errors, setErrors] = useState<FormError[]>([]);
  const [failure, setFailure] = useState<Failure | null>(null);
  const [submitting, setSubmitting] = useState(false);
  useBeforeUnload(dirty);

  const change = (next: Partial<MspDraft>) => {
    setDraft((d) => ({ ...d, ...next }));
    setDirty(true);
  };
  const setPerson = (who: Who) => (next: Partial<PersonDraft>) =>
    change({ [who]: { ...draft[who], ...next } });
  const setRow =
    <S extends 'income' | 'resources'>(section: S, i: number) =>
    (next: Partial<MspDraft[S][number]>) =>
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
    `${draft[who].given_name} ${draft[who].family_name}`.trim() || t(`msp.apply.${who}.title`);
  const whoOptions = people(draft).map((who) => ({ value: who, label: name(who) }));
  const ownerOptions = [
    ...whoOptions,
    ...(draft.has_spouse === 'yes'
      ? [{ value: 'both', label: t('msp.apply.resources.both') }]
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
      const created = await createMspApplication(toRequest(draft), user?.access_token ?? '');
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
        <Section title={t('msp.apply.application.title')}>
          <TextField
            id="application_date"
            type="date"
            label={t('msp.apply.fields.application_date')}
            value={draft.application_date}
            onChange={(v) => change({ application_date: v })}
          />
        </Section>
        <Section title={t('msp.apply.applicant.title')}>
          <PersonFields who="applicant" person={draft.applicant} set={setPerson('applicant')} />
        </Section>
        <Section title={t('msp.apply.spouse.title')}>
          <YesNoField
            id="has_spouse"
            label={t('msp.apply.fields.has_spouse')}
            hint={t('msp.apply.spouse.hint')}
            value={draft.has_spouse}
            onChange={(v) => change({ has_spouse: v })}
          />
          {draft.has_spouse === 'yes' && (
            <>
              <YesNoField
                id="spouse_applying"
                label={t('msp.apply.fields.spouse_applying')}
                hint={t('msp.apply.spouse.applyingHint')}
                value={draft.spouse_applying}
                onChange={(v) => change({ spouse_applying: v })}
              />
              <PersonFields who="spouse" person={draft.spouse} set={setPerson('spouse')} />
            </>
          )}
        </Section>
        <Section title={t('msp.apply.income.title')}>
          <p className="mb-4">{t('msp.apply.income.intro')}</p>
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
        <Section title={t('msp.apply.resources.title')}>
          <p className="mb-4">{t('msp.apply.resources.intro')}</p>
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
  applicationId,
  mayDecide,
  onReset,
}: {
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
          <Link to={`/msp/applications/${applicationId}`} className="underline">
            {t('intake.submitted.decide')}
          </Link>
        </p>
      )}
      <Button onClick={onReset}>{t('intake.submitted.another')}</Button>
    </>
  );
}

/** File a Medicare Savings Program application for a person, and a spouse who lives with them. */
export function MspApplicationPage() {
  const { t } = useTranslation();
  const [filed, setFiled] = useState<string | null>(null);
  // A new form each time, so nothing of the last application stays.
  const [form, setForm] = useState(0);
  return (
    <Page title={t('msp.apply.title')}>
      <Guard
        signedOut={t('msp.apply.signedOut')}
        permission="person:write"
        noPermission={t('intake.noPermission')}
      >
        {(me) =>
          filed ? (
            <Submitted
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
              <p className="mb-6">{t('msp.apply.notSaved')}</p>
              <Form key={form} onFiled={setFiled} />
            </>
          )
        }
      </Guard>
    </Page>
  );
}
