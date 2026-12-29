/**
 * Who signed an application and its Medicaid renewal forms (docs/architecture/signed-forms.md):
 * online, or as a worker recorded it. Whoever may record evidence can add what is missing, such as
 * a renewal form that came back by mail or was signed by telephone. It decides nothing.
 */
import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';

import { useMe } from '../auth/useMe';
import { Button } from '../components/Button';
import { FieldErrors } from '../components/fieldErrors';
import { Loaded } from '../components/Loaded';
import { RadioField, SelectField, TextField } from '../components/fields';
import { longDate, moment, monthOf, todayInRhodeIsland } from '../lib/format';
import {
  getSignedForms,
  recordSignedForm,
  retractSignedForm,
  signedErrors,
  toSigned,
  unsigned,
  type NewSignedForm,
  type SignableForm,
  type SignedForm,
  type SignedForms,
} from '../lib/signedForms';
import { SignedFields } from './SignedFields';
import { useRecords, type Save, type Who } from './useRecords';

interface About {
  application: string;
  snap: boolean;
  applicant: Who;
  people: Who[];
}

interface Recording extends About {
  saving: boolean;
  save: Save<SignedForms>;
}

function OnRecord({
  form,
  mayRecord,
  application,
  applicant,
  people,
  saving,
  save,
}: Recording & { form: SignedForm; mayRecord: boolean }) {
  const { t, i18n } = useTranslation();
  const date = (iso: string) => longDate(iso, i18n.language);
  const what =
    form.form === 'application'
      ? t('signedForms.forms.application')
      : t('signedForms.renewalOf', {
          month: monthOf(form.month as string, i18n.language),
          person: people.find((p) => p.id === form.person_id)?.name ?? applicant.name,
        });
  return (
    <li className="mb-4">
      <p>
        <strong>{what}</strong>
        {': '}
        {t('signedForms.signed', {
          name: form.name,
          as: t(`signedForms.signers.${form.signed_as}`),
          method: t(`signedForms.methods.${form.method}`),
          date: date(form.signed_on),
        })}
        {form.received_on && ` ${t('signedForms.came', { date: date(form.received_on) })}`}
      </p>
      {form.named === false && (
        <p className="mt-2 border-l-8 border-amber-600 bg-amber-50 p-4">
          {t('signedForms.notNamed', { name: form.name })}{' '}
          <Link to={`/people/${applicant.id}`} className="underline">
            {t('signedForms.nameThem')}
          </Link>
        </p>
      )}
      {mayRecord && (
        <div className="mt-2">
          <Button
            busy={saving}
            onClick={() => void save((token) => retractSignedForm(application, form.id, token))}
          >
            {t('signedForms.retract', { what })}
          </Button>
        </div>
      )}
    </li>
  );
}

function RecordForm({
  application,
  snap,
  applicant,
  people,
  saving,
  save,
  forms,
  months,
  month: chosenMonth,
  representatives,
}: Recording & {
  forms: SignableForm[];
  months: string[];
  month: string;
  representatives: SignedForms['representatives'];
}) {
  const { t, i18n } = useTranslation();
  const [chosen, setForm] = useState<SignableForm | ''>('');
  const [said, setSaid] = useState(unsigned);
  const [month, setMonth] = useState(chosenMonth);
  const [received, setReceived] = useState('');
  const [who, setWho] = useState('');
  const [errors, setErrors] = useState<{ id: string; text: string }[]>([]);
  const form = forms.length === 1 ? (forms[0] as SignableForm) : chosen;
  const renewal = form === 'renewal';
  const named = [
    ...new Set(representatives.filter((r) => form && r.forms.includes(form)).map((r) => r.name)),
  ];

  function submit(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    const today = todayInRhodeIsland();
    const needed = (id: string, code: string | false) =>
      code ? [{ id, text: t(`intake.errors.${code}`) }] : [];
    const dayCame = !received ? 'date' : received > today && 'futureDate';
    const wrong = [
      ...needed('signed-form', !form && 'required'),
      ...needed('signed-signed_as', !said.signed_as && 'required'),
      ...signedErrors(said).map(({ id, code }) => ({ id, text: t(`intake.errors.${code}`) })),
      ...needed('signed-month', renewal && !month && 'required'),
      ...needed('signed-received_on', renewal && dayCame),
    ];
    setErrors(wrong);
    if (wrong.length) {
      document.getElementById((wrong[0] as { id: string }).id)?.focus();
      return;
    }
    const body = {
      form,
      ...toSigned(said),
      ...(renewal && { month, received_on: received, ...(who && { person_id: who }) }),
    } as NewSignedForm;
    void save(
      (token) => recordSignedForm(application, body, token),
      () => {
        setForm('');
        setSaid(unsigned());
        setReceived('');
        setWho('');
      },
    );
  }

  return (
    <form noValidate autoComplete="off" onSubmit={submit}>
      <h3 className="mb-2 font-semibold">{t('signedForms.add')}</h3>
      <FieldErrors.Provider value={errors}>
        {forms.length > 1 && (
          <RadioField
            id="signed-form"
            label={t('signedForms.formLabel')}
            value={form}
            onChange={(v) => setForm(v as SignableForm)}
            options={forms.map((value) => ({ value, label: t(`signedForms.forms.${value}`) }))}
          />
        )}
        {renewal && (
          <>
            <SelectField
              id="signed-month"
              label={t('signedForms.monthLabel')}
              hint={t('signedForms.monthHint')}
              value={month}
              onChange={setMonth}
              options={months.map((value) => ({ value, label: monthOf(value, i18n.language) }))}
            />
            {people.length > 1 && (
              <SelectField
                id="signed-person"
                label={t('signedForms.personLabel')}
                required={false}
                blank={t('signedForms.everyone')}
                value={who}
                onChange={setWho}
                options={people.map((p) => ({ value: p.id, label: p.name }))}
              />
            )}
          </>
        )}
        <SignedFields
          said={said}
          onChange={setSaid}
          snap={snap}
          names={{
            applicant: applicant.name,
            ...(named.length === 1 && { representative: named[0] }),
          }}
          required
        />
        {renewal && (
          <TextField
            id="signed-received_on"
            type="date"
            label={t('signedForms.receivedLabel')}
            hint={t('signedForms.receivedHint')}
            value={received}
            onChange={setReceived}
          />
        )}
      </FieldErrors.Provider>
      <Button type="submit" busy={saving}>
        {t('signedForms.submit')}
      </Button>
    </form>
  );
}

/** `months`: those a renewal form can be for; none for SNAP, whose recertification is another
 * application. `month`: the one being decided, chosen to begin with. */
export function SignedFormsPanel({
  months = [],
  month = '',
  ...about
}: About & { months?: string[]; month?: string }) {
  const { t, i18n } = useTranslation();
  const mayRecord = useMe().data?.permissions.includes('evidence:record') ?? false;
  const { application, snap } = about;
  const { query, saving, problem, saved, save } = useRecords(
    ['signed-forms', application],
    (token) => getSignedForms(application, token),
  );
  const recording = { ...about, saving, save };

  return (
    <section className="mb-6" aria-labelledby="signed-forms-heading">
      <h2 id="signed-forms-heading" className="mb-2 text-xl font-bold">
        {t('signedForms.title')}
      </h2>
      <Loaded
        query={query}
        loading={t('signedForms.loading')}
        problem={() => t('signedForms.error')}
      >
        {({ online, forms, representatives }) => {
          const signed = online !== null || forms.some((f) => f.form === 'application');
          const open: SignableForm[] = [
            ...(signed ? [] : (['application'] as const)),
            ...(months.length ? (['renewal'] as const) : []),
          ];
          return (
            <>
              {!signed && (
                <p className="mb-4 border-l-8 border-amber-600 bg-amber-50 p-4">
                  {t(`signedForms.missing.${snap ? 'snap' : 'medicaid'}`)}
                </p>
              )}
              {(online || forms.length > 0) && (
                <ul className="mb-4 list-disc pl-6">
                  {online && (
                    <li className="mb-4">
                      <strong>{t('signedForms.forms.application')}</strong>
                      {': '}
                      {t('signedForms.online', {
                        name: online.name,
                        as: t(`signedForms.signers.${online.signed_as}`),
                        at: moment(online.signed_at, i18n.language),
                      })}
                    </li>
                  )}
                  {forms.map((form) => (
                    <OnRecord key={form.id} form={form} mayRecord={mayRecord} {...recording} />
                  ))}
                </ul>
              )}
              {problem && (
                <p role="alert" className="mb-4 border-l-8 border-red-800 bg-red-50 p-4">
                  {t([`signedForms.problem.${problem}`, 'signedForms.problem.error'])}
                </p>
              )}
              <p role="status" className="mb-4">
                {saved && t('signedForms.saved')}
              </p>
              {mayRecord && open.length > 0 && (
                <RecordForm
                  key={open.join()}
                  forms={open}
                  months={months}
                  month={month}
                  representatives={representatives}
                  {...recording}
                />
              )}
            </>
          );
        }}
      </Loaded>
    </section>
  );
}
