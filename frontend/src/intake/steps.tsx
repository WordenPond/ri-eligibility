import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { Button } from '../components/Button';
import {
  EXPENSE_TYPES,
  FREQUENCIES,
  INCOME_FREQUENCIES,
  INCOME_TYPES,
  INTAKE_CITIZENSHIP,
  RELATIONSHIP_KINDS,
  fitsUse,
  RESOURCE_TYPES,
  usesFor,
} from '../lib/snapApplications';
import { ONE_RELATIONSHIP_KINDS } from '../lib/oneApplication';
import { asksBusiness } from './request';
import { costTypesOf, costWords, GIVEN_TO, giversOf, payersOf } from './care';
import {
  addRow,
  asksSnap,
  fieldId,
  fieldNames,
  groupingsOf,
  groupsOf,
  removeRow,
  rowsOf,
  updateRow,
  type Grouping,
  type GroupingName,
  type Rows,
  type RowSection,
} from './draft';
import { labelKey } from './errors';
import { CheckField, SelectField, TextField, YesNoField } from '../components/fields';
import { POWERS, REPRESENTATIVE_BASES, type RepresentativeProgram } from '../lib/representatives';
import { groupSentence, personLabel, relationshipSentence } from './labels';
import { useIntake, useOnline } from './useIntake';
import { useSigner } from './useSigner';

interface StepProps {
  focus: (id: string) => void;
}

/** Choices and field wiring shared by every row of a section. */
function useSection<S extends RowSection>(section: S) {
  const { t } = useTranslation();
  const { draft, setDraft } = useIntake();
  const people = draft.people.map((p) => ({ value: p.id, label: personLabel(draft, p.id, t) }));
  const choices = (group: string, values: readonly string[]) =>
    values.map((value) => ({ value, label: t(`intake.${group}.${value}`) }));
  const field = (row: Rows[S], name: string & keyof Rows[S]) => ({
    id: fieldId(section, row.id, name),
    label: t(labelKey(draft, section, row.id, name)),
    value: row[name] as string,
    onChange: (value: string) =>
      setDraft(updateRow(draft, section, row.id, { [name]: value } as Partial<Rows[S]>)),
  });
  return { t, draft, setDraft, people, choices, field };
}

/** The rows of one section, with add and remove. Focus follows the row added or removed. */
function RowList<S extends RowSection>({
  section,
  focus,
  begin,
  children,
}: StepProps & {
  section: S;
  /** What a new row starts with, when something about it is known already. */
  begin?: () => Partial<Rows[S]>;
  children: (row: Rows[S]) => ReactNode;
}) {
  const { t } = useTranslation();
  const { draft, setDraft } = useIntake();
  const rows = rowsOf(draft, section);
  const key: string = section;
  const addId = `${section}-add`;

  function add() {
    const [next, id] = addRow(draft, section);
    setDraft(begin ? updateRow(next, section, id, begin()) : next);
    focus(fieldId(section, id, fieldNames(section)[0] as string));
  }
  function remove(id: string) {
    if (section === 'people') {
      const name = personLabel(draft, id, t);
      if (!window.confirm(t('intake.people.confirmRemove', { name }))) return;
    }
    setDraft(removeRow(draft, section, id));
    focus(addId);
  }

  return (
    <>
      {section !== 'people' && rows.length === 0 && (
        <p className="mb-4">{t(`intake.none.${key}`)}</p>
      )}
      {rows.map((row, i) => (
        <fieldset key={row.id} className="mb-4 rounded border border-slate-400 p-4">
          <legend className="px-1 text-lg font-semibold">
            {t(`intake.rows.${key}`, { n: i + 1 })}
          </legend>
          {children(row)}
          {(section !== 'people' || rows.length > 1) && (
            <Button onClick={() => remove(row.id)}>
              {t('intake.remove', { row: t(`intake.rows.${key}`, { n: i + 1 }) })}
            </Button>
          )}
        </fieldset>
      ))}
      <div className="mb-6">
        <Button id={addId} onClick={add}>
          {t(`intake.add.${key}`)}
        </Button>
      </div>
    </>
  );
}

export function PeopleStep({ focus }: StepProps) {
  const { t, draft, setDraft, people, choices, field } = useSection('people');
  const one = draft.form === 'one';
  // Filed online, it is dated the day it is received: there is no date to give.
  const online = useOnline();
  const citizenshipHint = online
    ? 'applyOnline.people.citizenshipHint'
    : one
      ? 'apply.people.citizenshipHint'
      : 'intake.people.citizenshipHint';
  return (
    <>
      {!online && (
        <TextField
          id="application_date"
          type="date"
          label={t('intake.fields.application_date')}
          value={draft.application_date}
          onChange={(application_date) => setDraft({ ...draft, application_date })}
        />
      )}
      <RowList section="people" focus={focus}>
        {(p) => (
          <>
            <TextField {...field(p, 'given_name')} maxLength={100} />
            <TextField {...field(p, 'family_name')} maxLength={100} />
            <TextField {...field(p, 'birth_date')} type="date" />
            <SelectField
              {...field(p, 'citizenship_status')}
              hint={t(citizenshipHint)}
              options={choices('citizenship', INTAKE_CITIZENSHIP)}
            />
            <YesNoField {...field(p, 'disabled')} hint={t('intake.people.disabledHint')} />
          </>
        )}
      </RowList>
      <SelectField
        id="applicant"
        label={t('intake.fields.applicant')}
        value={draft.applicant}
        onChange={(applicant) => setDraft({ ...draft, applicant })}
        options={people}
      />
    </>
  );
}

/** True when the dates of birth suggest that the two people were entered the wrong way round. */
function looksReversed(people: Rows['people'][], { kind, a, b }: Rows['relationships']): boolean {
  if (kind === 'spouse' || kind === 'sibling') return false;
  const born = (ref: string) => people.find((p) => p.id === ref)?.birth_date;
  const [first, second] = [born(a), born(b)];
  return !!first && !!second && a !== b && first >= second;
}

export function RelationshipsStep({ focus }: StepProps) {
  const { t, draft, setDraft, people, choices, field } = useSection('relationships');
  const one = draft.form === 'one';
  if (draft.people.length === 1) return <p className="mb-4">{t('intake.onePerson')}</p>;
  return (
    <RowList section="relationships" focus={focus}>
      {(r) => (
        <>
          <SelectField
            {...field(r, 'kind')}
            hint={t(one ? 'apply.relationships.kindHint' : 'intake.relationships.kindHint')}
            options={choices(
              'relationshipKinds',
              one ? ONE_RELATIONSHIP_KINDS : RELATIONSHIP_KINDS,
            )}
          />
          {r.kind && (
            <>
              <SelectField {...field(r, 'a')} options={people} />
              <SelectField {...field(r, 'b')} options={people} />
            </>
          )}
          <div aria-live="polite">
            {r.kind && r.a && r.b && r.a !== r.b && (
              <p className="mb-4 rounded bg-slate-100 p-3">
                {t('intake.relationships.youEntered')}{' '}
                <strong>{relationshipSentence(draft, r, t)}</strong>
              </p>
            )}
            {looksReversed(draft.people, r) && (
              <p className="mb-2 rounded border border-amber-600 bg-amber-50 p-3">
                {t('intake.relationships.reversed', {
                  a: personLabel(draft, r.a, t),
                  b: personLabel(draft, r.b, t),
                })}
              </p>
            )}
          </div>
          {looksReversed(draft.people, r) && (
            <div className="mb-4">
              <Button
                onClick={() => {
                  setDraft(updateRow(draft, 'relationships', r.id, { a: r.b, b: r.a }));
                  focus(fieldId('relationships', r.id, 'a'));
                }}
              >
                {t('intake.relationships.swap')}
              </Button>
            </div>
          )}
        </>
      )}
    </RowList>
  );
}

function GroupingQuestion({ name }: { name: GroupingName }) {
  const { t } = useTranslation();
  const { draft, setDraft } = useIntake();
  const grouping = draft[name];
  const set = (patch: Partial<Grouping>) =>
    setDraft({ ...draft, [name]: { ...grouping, ...patch } });
  const options = draft.people.map((_, i) => ({
    value: String(i + 1),
    label: t(`intake.grouping.${name}.group`, { n: i + 1 }),
  }));
  return (
    <div className="mb-8">
      <YesNoField
        id={name}
        label={t(`intake.grouping.${name}.question`)}
        hint={t(`intake.grouping.${name}.hint`)}
        value={grouping.everyone}
        onChange={(everyone) => set({ everyone })}
      />
      {grouping.everyone === 'no' && (
        <fieldset className="rounded border border-slate-400 p-4">
          <legend className="px-1 font-semibold">{t(`intake.grouping.${name}.assign`)}</legend>
          {draft.people.map((p) => (
            <SelectField
              key={p.id}
              id={`${name}-${p.id}`}
              label={personLabel(draft, p.id, t)}
              value={grouping.groups[p.id] ?? ''}
              onChange={(g) => set({ groups: { ...grouping.groups, [p.id]: g } })}
              options={options}
            />
          ))}
        </fieldset>
      )}
      <ul aria-live="polite" className="mt-2 list-disc pl-6">
        {grouping.everyone &&
          groupsOf(draft, name).map((g) => (
            <li key={g.join()}>{groupSentence(draft, name, g, t)}</li>
          ))}
      </ul>
    </div>
  );
}

export function LivingStep() {
  const { t } = useTranslation();
  const { draft } = useIntake();
  if (draft.people.length === 1) return <p className="mb-4">{t('intake.onePerson')}</p>;
  return groupingsOf(draft).map((g) => <GroupingQuestion key={g} name={g} />);
}

export function IncomeStep({ focus }: StepProps) {
  const { t, draft, people, choices, field } = useSection('income');
  return (
    <RowList section="income" focus={focus}>
      {(r) => (
        <>
          <SelectField {...field(r, 'person')} options={people} />
          <SelectField {...field(r, 'type')} options={choices('incomeTypes', INCOME_TYPES)} />
          {r.type === 'foster_care' && (
            <SelectField
              {...field(r, 'for_person')}
              hint={t('intake.income.forPersonHint')}
              options={people.filter((p) => p.value !== r.person)}
            />
          )}
          <TextField
            {...field(r, 'amount')}
            hint={t(`intake.income.${r.frequency === 'hourly' ? 'rateHint' : 'amountHint'}`)}
            inputMode="decimal"
          />
          <SelectField
            {...field(r, 'frequency')}
            options={choices('frequencies', INCOME_FREQUENCIES)}
          />
          {r.frequency === 'hourly' && (
            <TextField
              {...field(r, 'hours_per_week')}
              hint={t('intake.income.hoursHint')}
              inputMode="decimal"
            />
          )}
          {draft.form === 'one' && asksBusiness(r) && (
            <TextField
              {...field(r, 'business_expenses')}
              hint={t('ssi.apply.income.businessHint')}
              required={false}
              inputMode="decimal"
            />
          )}
        </>
      )}
    </RowList>
  );
}

export function ExpensesStep({ focus }: StepProps) {
  const { t, people, choices, field } = useSection('expenses');
  return (
    <RowList section="expenses" focus={focus}>
      {(r) => (
        <>
          <SelectField {...field(r, 'type')} options={choices('expenseTypes', EXPENSE_TYPES)} />
          <TextField
            {...field(r, 'amount')}
            hint={t('intake.expenses.amountHint')}
            inputMode="decimal"
          />
          <SelectField {...field(r, 'frequency')} options={choices('frequencies', FREQUENCIES)} />
          <SelectField {...field(r, 'paid_by')} options={people} />
        </>
      )}
    </RowList>
  );
}

export function ResourcesStep({ focus }: StepProps) {
  const { t, draft, people, choices, field } = useSection('resources');
  const one = draft.form === 'one';
  return (
    <RowList section="resources" focus={focus}>
      {(r) => (
        <>
          <SelectField {...field(r, 'type')} options={choices('resourceTypes', RESOURCE_TYPES)} />
          {asksSnap(draft) && usesFor(r.type).length > 0 && (
            <SelectField
              {...field(r, 'use')}
              value={fitsUse(r.type, r.use) ? r.use : ''}
              hint={t('intake.resources.useHint')}
              required={false}
              options={usesFor(r.type).map((value) => ({
                value,
                label: t(`record.uses.${value}`),
              }))}
            />
          )}
          {asksSnap(draft) && r.type === 'vehicle' && (
            <SelectField
              {...field(r, 'licensed')}
              hint={t('intake.resources.licensedHint')}
              required={false}
              options={(['yes', 'no'] as const).map((v) => ({ value: v, label: t(`intake.${v}`) }))}
            />
          )}
          <TextField
            {...field(r, 'value')}
            hint={t('intake.resources.valueHint')}
            inputMode="decimal"
          />
          {one && (
            <TextField
              {...field(r, 'owed')}
              hint={t('apply.resources.owedHint')}
              required={false}
              inputMode="decimal"
            />
          )}
          <SelectField
            {...field(r, 'owner')}
            hint={one ? undefined : t('intake.resources.ownerHint')}
            options={people}
          />
          {one && people.length > 1 && (
            <SelectField
              {...field(r, 'owner2')}
              hint={t('apply.resources.owner2Hint')}
              required={false}
              blank={t('apply.resources.nobodyElse')}
              options={people.filter((p) => p.value !== r.owner)}
            />
          )}
        </>
      )}
    </RowList>
  );
}

/** What someone who asks for long-term care, or their spouse at home, gave away (#42). */
export function TransfersStep({ focus }: StepProps) {
  const { t, draft, people, field } = useSection('transfers');
  const givers = giversOf(draft);
  return (
    <RowList
      section="transfers"
      focus={focus}
      begin={() => (givers.length === 1 ? { by: givers[0] } : {})}
    >
      {(r) => (
        <>
          <SelectField
            {...field(r, 'by')}
            value={givers.includes(r.by) ? r.by : ''}
            options={people.filter((p) => givers.includes(p.value))}
          />
          <TextField
            {...field(r, 'transferred_on')}
            type="date"
            hint={t('apply.care.hints.transferred_on')}
          />
          <TextField
            {...field(r, 'equity_value')}
            hint={t('apply.care.hints.equity_value')}
            inputMode="decimal"
          />
          <TextField
            {...field(r, 'received')}
            hint={t('apply.care.hints.received')}
            required={false}
            inputMode="decimal"
          />
          <TextField
            {...field(r, 'returned')}
            hint={t('apply.care.hints.returned')}
            required={false}
            inputMode="decimal"
          />
          <SelectField
            {...field(r, 'exemption')}
            hint={t('apply.care.hints.exemption')}
            required={false}
            blank={t('apply.care.noneOfThese')}
            options={GIVEN_TO.map((value) => ({
              value,
              label: t(`ltss.apply.transfers.exemptions.${value}`),
            }))}
          />
        </>
      )}
    </RowList>
  );
}

/** What they pay a month, which decides what they pay toward their care. */
export function CostsStep({ focus }: StepProps) {
  const { t, draft, people, field } = useSection('costs');
  const payers = payersOf(draft);
  return (
    <RowList
      section="costs"
      focus={focus}
      begin={() => (payers.length === 1 ? { person: payers[0] } : {})}
    >
      {(r) => (
        <>
          <SelectField
            {...field(r, 'person')}
            value={payers.includes(r.person) ? r.person : ''}
            options={people.filter((p) => payers.includes(p.value))}
          />
          <SelectField
            {...field(r, 'type')}
            value={costTypesOf(draft, r.person).includes(r.type) ? r.type : ''}
            options={costTypesOf(draft, r.person).map((value) => ({
              value,
              label: t(costWords(value)),
            }))}
          />
          <TextField
            {...field(r, 'amount')}
            hint={t('apply.care.hints.amount')}
            inputMode="decimal"
          />
        </>
      )}
    </RowList>
  );
}

/** Who acts for someone (#42; 42 CFR 435.923, 7 CFR 273.2(n)). Optional: a worker can also
 * record one on the person's page later. */
export function RepresentativesStep({ focus }: StepProps) {
  const { t, draft, people, choices, field } = useSection('representatives');
  const forSomeone = useSigner().signer === 'representative';
  const box = (r: Rows['representatives'], name: Exclude<keyof Rows['representatives'], 'id'>) => {
    const { id, label, value, onChange } = field(r, name);
    return (
      <CheckField
        key={name}
        id={id}
        label={label}
        checked={value === 'yes'}
        onChange={(checked) => onChange(checked ? 'yes' : '')}
      />
    );
  };
  const programs: RepresentativeProgram[] = [
    ...(draft.people.some((p) => draft.programs.people[p.id]?.length)
      ? (['medicaid'] as const)
      : []),
    ...(asksSnap(draft) ? (['snap'] as const) : []),
  ];
  /** A representative who files it says who they are once: a row for another program starts with
   * what they said on the last one. */
  function begin(): Partial<Rows['representatives']> {
    const last = draft.representatives.at(-1);
    const named = draft.representatives.map((r) => r.program);
    const program = programs.find((p) => !named.includes(p)) ?? '';
    return {
      ...(last && {
        name: last.name,
        organization: last.organization,
        basis: last.basis,
        signed_on: last.signed_on,
        line1: last.line1,
        city: last.city,
        state: last.state,
        zip5: last.zip5,
      }),
      program,
      person: program === 'snap' ? draft.applicant : (last?.person ?? draft.applicant),
    };
  }
  return (
    <>
      <RowList section="representatives" focus={focus} begin={forSomeone ? begin : undefined}>
        {(r) => (
          <>
            <SelectField
              {...field(r, 'person')}
              hint={t('apply.representatives.personHint')}
              options={people}
            />
            <SelectField
              {...field(r, 'program')}
              options={choices('representativePrograms', programs)}
            />
            <TextField {...field(r, 'name')} maxLength={200} />
            <TextField {...field(r, 'organization')} maxLength={200} required={false} />
            <SelectField
              {...field(r, 'basis')}
              options={choices('representativeBases', REPRESENTATIVE_BASES)}
            />
            <TextField
              {...field(r, 'signed_on')}
              type="date"
              hint={t('apply.representatives.signedHint')}
            />
            {r.program && (
              <fieldset className="mb-4">
                <legend className="mb-1 font-semibold">
                  {t(`apply.representatives.powers.${r.program}`)}
                </legend>
                {POWERS[r.program].map((power) => box(r, power))}
              </fieldset>
            )}
            {r.program === 'medicaid' && (
              <>
                {box(r, 'provider_or_staff')}
                {r.provider_or_staff && box(r, 'confidentiality_affirmed')}
              </>
            )}
            {r.program === 'snap' && (
              <>
                {box(r, 'agency_employee_or_retailer')}
                {r.agency_employee_or_retailer && box(r, 'written_approval')}
                {box(r, 'disqualified_for_fraud')}
              </>
            )}
            <fieldset className="mb-4">
              <legend className="mb-1 font-semibold">{t('apply.representatives.address')}</legend>
              <TextField {...field(r, 'line1')} maxLength={100} required={false} />
              <TextField {...field(r, 'city')} maxLength={60} required={false} />
              <TextField {...field(r, 'state')} maxLength={2} required={false} />
              <TextField {...field(r, 'zip5')} maxLength={5} required={false} inputMode="numeric" />
            </fieldset>
          </>
        )}
      </RowList>
    </>
  );
}
