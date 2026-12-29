import { useTranslation } from 'react-i18next';

import { monthOf } from '../lib/format';
import { ManyField, RadioField, SelectField, TextField } from '../components/fields';
import { applies, type Answers } from './draft';
import { isMaskedSsn, questionId } from './errors';
import { personLabel } from './labels';
import { careQuestions } from './care';
import { chosen } from './question';
import { householdQuestions, personQuestions, UNKNOWN, type Question } from './questions';
import { useIntake } from './useIntake';

export function QuestionFields({
  questions,
  answers,
  person,
  section,
  onChange,
}: {
  questions: Question[];
  answers: Answers;
  person?: string;
  section?: 'about' | 'care';
  onChange: (answers: Answers) => void;
}) {
  const { t, i18n } = useTranslation();
  const { draft } = useIntake();
  return questions.map((q) => {
    const field = {
      id: questionId(q.name, person, section),
      label: t(q.label),
      hint:
        q.kind === 'ssn' && isMaskedSsn(answers[q.name] ?? '')
          ? t('intake.ssnKept')
          : q.hint && t(q.hint),
      value: answers[q.name] ?? '',
      onChange: (value: string) => onChange({ ...answers, [q.name]: value }),
      required: !q.optional,
    };
    const unknown = { value: UNKNOWN, label: t('intake.unknown') };
    if (q.kind === 'yesNo') {
      const options = ['yes', 'no'].map((value) => ({ value, label: t(`intake.${value}`) }));
      const choices = q.knowable === false ? options : [...options, unknown];
      return <RadioField key={q.name} {...field} options={choices} />;
    }
    if (q.kind === 'choice' || q.kind === 'number' || q.kind === 'person') {
      const words = (value: string) =>
        q.kind === 'person'
          ? personLabel(draft, value, t)
          : q.kind === 'number'
            ? value
            : t(`${q.words}.${value}`);
      const options = (q.values ?? []).map((value) => ({ value, label: words(value) }));
      const choices = q.kind !== 'choice' || q.knowable === false ? options : [...options, unknown];
      return (
        <SelectField key={q.name} {...field} options={choices} blank={q.empty && t(q.empty)} />
      );
    }
    if (q.kind === 'month') {
      const options = (q.values ?? []).map((value) => ({
        value,
        label: monthOf(value, i18n.language),
      }));
      return (
        <SelectField key={q.name} {...field} options={options} blank={q.empty && t(q.empty)} />
      );
    }
    if (q.kind === 'many') {
      const options = (q.values ?? []).map((value) => ({ value, label: t(`${q.words}.${value}`) }));
      return (
        <ManyField
          key={q.name}
          id={field.id}
          label={field.label}
          hint={field.hint}
          values={chosen(field.value)}
          onChange={(values) => field.onChange(values.join(','))}
          options={options}
          alone={q.alone}
        />
      );
    }
    if (q.kind === 'date' || q.kind === 'dueDate') {
      return <TextField key={q.name} {...field} type="date" />;
    }
    const limit =
      q.limit ?? { text: 60, state: 2, zip5: 5, hours: 6, ssn: 11, phone: 14, money: 15 }[q.kind];
    const inputMode = {
      phone: 'tel',
      text: undefined,
      state: undefined,
      zip5: 'numeric',
      hours: 'decimal',
      money: 'decimal',
      ssn: 'numeric',
    } as const;
    return <TextField key={q.name} {...field} maxLength={limit} inputMode={inputMode[q.kind]} />;
  });
}

export function HouseholdStep() {
  const { draft, ages, setDraft } = useIntake();
  return (
    <QuestionFields
      questions={householdQuestions(draft, ages)}
      answers={draft.household}
      onChange={(household) => setDraft({ ...draft, household })}
    />
  );
}

export function AboutStep() {
  const { t } = useTranslation();
  const { draft, ages, setDraft } = useIntake();
  return draft.people.map(({ id }) => (
    <fieldset key={id} className="mb-4 rounded border border-slate-400 p-4">
      <legend className="px-1 text-lg font-semibold">{personLabel(draft, id, t)}</legend>
      <QuestionFields
        questions={personQuestions(draft, id, ages)}
        answers={draft.about[id] ?? {}}
        person={id}
        onChange={(answers) => setDraft({ ...draft, about: { ...draft.about, [id]: answers } })}
      />
    </fieldset>
  ));
}

/** What only long-term care asks, of each person who asks for it (#42). */
export function CareStep() {
  const { t } = useTranslation();
  const { draft, setDraft } = useIntake();
  return draft.people
    .filter(({ id }) => applies(draft, id, 'ltss'))
    .map(({ id }) => (
      <fieldset key={id} className="mb-4 rounded border border-slate-400 p-4">
        <legend className="px-1 text-lg font-semibold">{personLabel(draft, id, t)}</legend>
        <QuestionFields
          questions={careQuestions(draft, id)}
          answers={draft.care[id] ?? {}}
          person={id}
          section="care"
          onChange={(answers) => setDraft({ ...draft, care: { ...draft.care, [id]: answers } })}
        />
      </fieldset>
    ));
}
