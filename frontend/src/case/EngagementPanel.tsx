/**
 * Work and community engagement recorded on a MAGI application after it was filed (#46,
 * docs/architecture/community-engagement.md; 42 CFR 435.557(b)(4)): what someone did in a month,
 * and what excludes them. For workers who may record evidence. It decides nothing. The API has no
 * reading of what is on record, so the panel says what each answer does to it.
 */
import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';

import { Button } from '../components/Button';
import { CheckField, SelectField, TextField } from '../components/fields';
import { monthOf, todayInRhodeIsland } from '../lib/format';
import {
  EDUCATION,
  engagementMonths,
  EXCLUSIONS,
  HARDSHIPS,
  recordEngagement,
  SOURCES,
  type EngagementMonth,
  type ExclusionQuestion,
} from '../lib/medicaidChecks';
import { Outcome } from './Outcome';
import type { Who } from './useRecords';
import { useSend } from './useSend';

interface Props {
  application: string;
  /** Those applying: nobody else has to show it. */
  people: Who[];
}

const HOURS = ['work_hours', 'community_service_hours', 'work_program_hours'] as const;
const SCHOOL_HOURS = ['credit_hours', 'class_hours'] as const;
type HoursField = (typeof HOURS)[number] | (typeof SCHOOL_HOURS)[number];

const most = (field: HoursField) => (field === 'credit_hours' ? 60 : 744); // as the API takes them
const goodHours = (field: HoursField, value: string) =>
  /^\d{1,3}(\.\d{1,2})?$/.test(value) && Number(value) <= most(field);

function WhoAndSource({
  prefix,
  people,
  who,
  setWho,
  source,
  setSource,
}: {
  prefix: string;
  people: Who[];
  who: string;
  setWho: (id: string) => void;
  source: string;
  setSource: (source: string) => void;
}) {
  const { t } = useTranslation();
  return (
    <>
      <SelectField
        id={`${prefix}-person`}
        label={t('engagement.person')}
        value={who}
        onChange={setWho}
        options={people.map((p) => ({ value: p.id, label: p.name }))}
      />
      <SelectField
        id={`${prefix}-source`}
        label={t('engagement.sourceLabel')}
        value={source}
        onChange={setSource}
        options={SOURCES.map((value) => ({ value, label: t(`engagement.source.${value}`) }))}
      />
    </>
  );
}

function Problem({ code }: { code: string }) {
  const { t } = useTranslation();
  return (
    <p role="alert" className="mb-4 font-semibold text-red-800">
      {t(`engagement.${code}`)}
    </p>
  );
}

function MonthForm({ application, people, applied }: Props & { applied: string }) {
  const { t, i18n } = useTranslation();
  const [who, setWho] = useState('');
  const [source, setSource] = useState('');
  const [month, setMonth] = useState('');
  const [hours, setHours] = useState<Partial<Record<HoursField, string>>>({});
  const [education, setEducation] = useState('');
  const [hardship, setHardship] = useState<string[]>([]);
  const [wrong, setWrong] = useState<string | null>(null);
  const { send, ...sending } = useSend();
  const asked = education === 'less_than_half_time' ? [...HOURS, ...SCHOOL_HOURS] : HOURS;

  function submit(event: FormEvent) {
    event.preventDefault();
    const given = asked
      .map((field) => [field, hours[field]?.trim() ?? ''] as const)
      .filter(([, value]) => value);
    const problem =
      !who || !source || !month
        ? 'missing'
        : given.some(([field, value]) => !goodHours(field, value))
          ? 'badHours'
          : !given.length && !education && !hardship.length
            ? 'nothingSaid'
            : null;
    setWrong(problem);
    if (problem || sending.busy) return;
    const said: EngagementMonth = {
      month,
      ...Object.fromEntries(given),
      ...(education && { education }),
      ...(hardship.length && { hardship }),
    };
    void send(
      (token) => recordEngagement(application, { person_id: who, source, months: [said] }, token),
      () => {
        // Whom it is about and who said so stay, for the next month.
        setMonth('');
        setHours({});
        setEducation('');
        setHardship([]);
      },
    );
  }

  const field = (name: HoursField) => (
    <TextField
      key={name}
      id={`engagement-${name}`}
      label={t(`engagement.${name}`)}
      required={false}
      inputMode="decimal"
      value={hours[name] ?? ''}
      onChange={(value) => setHours({ ...hours, [name]: value })}
    />
  );

  return (
    <form noValidate autoComplete="off" onSubmit={submit}>
      <h3 className="mb-2 font-semibold">{t('engagement.monthTitle')}</h3>
      <p className="mb-4">{t('engagement.monthAbout')}</p>
      <WhoAndSource prefix="engagement" {...{ people, who, setWho, source, setSource }} />
      <SelectField
        id="engagement-month"
        label={t('engagement.month')}
        value={month}
        onChange={setMonth}
        options={engagementMonths(applied, todayInRhodeIsland()).map((value) => ({
          value,
          label: monthOf(value, i18n.language),
        }))}
      />
      {HOURS.map(field)}
      <SelectField
        id="engagement-education"
        label={t('engagement.education')}
        required={false}
        blank={t('engagement.notAsked')}
        value={education}
        onChange={setEducation}
        options={EDUCATION.map((value) => ({ value, label: t(`explain.choices.${value}`) }))}
      />
      {education === 'less_than_half_time' && SCHOOL_HOURS.map(field)}
      <fieldset className="mb-4">
        <legend className="mb-1 font-semibold">{t('engagement.hardship')}</legend>
        {HARDSHIPS.map((value) => (
          <CheckField
            key={value}
            id={`engagement-${value}`}
            label={t(`explain.choices.${value}`)}
            checked={hardship.includes(value)}
            onChange={(on) =>
              setHardship(on ? [...hardship, value] : hardship.filter((h) => h !== value))
            }
          />
        ))}
      </fieldset>
      {wrong && <Problem code={wrong} />}
      <Button type="submit" busy={sending.busy}>
        {t('engagement.monthSubmit')}
      </Button>
      <Outcome sending={sending} saved={t('checks.saved')} />
    </form>
  );
}

function ExclusionsForm({ application, people }: Props) {
  const { t } = useTranslation();
  const [who, setWho] = useState('');
  const [source, setSource] = useState('');
  const [answers, setAnswers] = useState<Partial<Record<ExclusionQuestion, string>>>({});
  const [wrong, setWrong] = useState<string | null>(null);
  const { send, ...sending } = useSend();

  function submit(event: FormEvent) {
    event.preventDefault();
    const given = EXCLUSIONS.filter((question) => answers[question]);
    const problem = !who || !source ? 'missingWho' : given.length ? null : 'nothingSaid';
    setWrong(problem);
    if (problem || sending.busy) return;
    const exclusions = Object.fromEntries(given.map((q) => [q, answers[q] === 'yes']));
    void send(
      (token) => recordEngagement(application, { person_id: who, source, exclusions }, token),
      () => {
        setWho('');
        setSource('');
        setAnswers({});
      },
    );
  }

  return (
    <form noValidate autoComplete="off" onSubmit={submit}>
      <h3 className="mb-2 font-semibold">{t('engagement.exclusionsTitle')}</h3>
      <p className="mb-4">{t('engagement.exclusionsAbout')}</p>
      <WhoAndSource prefix="exclusions" {...{ people, who, setWho, source, setSource }} />
      {EXCLUSIONS.map((question) => (
        <SelectField
          key={question}
          id={`exclusion-${question}`}
          label={t(`engagement.exclusion.${question}`)}
          required={false}
          blank={t('engagement.notAsked')}
          value={answers[question] ?? ''}
          onChange={(value) => setAnswers({ ...answers, [question]: value })}
          options={['yes', 'no'].map((value) => ({ value, label: t(`intake.${value}`) }))}
        />
      ))}
      {wrong && <Problem code={wrong} />}
      <Button type="submit" busy={sending.busy}>
        {t('engagement.exclusionsSubmit')}
      </Button>
      <Outcome sending={sending} saved={t('checks.saved')} />
    </form>
  );
}

export function EngagementPanel(props: Props & { applied: string }) {
  const { t } = useTranslation();
  return (
    <section className="mb-6">
      <h2 className="mb-2 text-xl font-bold">{t('engagement.title')}</h2>
      <p className="mb-4">{t('engagement.about')}</p>
      <MonthForm {...props} />
      <ExclusionsForm {...props} />
    </section>
  );
}
