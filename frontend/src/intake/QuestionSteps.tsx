import { useTranslation } from 'react-i18next';

import { RadioField, SelectField, TextField } from '../components/fields';
import type { Answers } from './draft';
import { questionId } from './errors';
import { personLabel } from './labels';
import { householdQuestions, personQuestions, UNKNOWN, type Question } from './questions';
import { useIntake } from './useIntake';

function QuestionFields({
  questions,
  answers,
  person,
  onChange,
}: {
  questions: Question[];
  answers: Answers;
  person?: string;
  onChange: (answers: Answers) => void;
}) {
  const { t } = useTranslation();
  return questions.map((q) => {
    const field = {
      id: questionId(q.name, person),
      label: t(q.label),
      hint: q.hint && t(q.hint),
      value: answers[q.name] ?? '',
      onChange: (value: string) => onChange({ ...answers, [q.name]: value }),
      required: !q.optional,
    };
    const unknown = { value: UNKNOWN, label: t('intake.unknown') };
    if (q.kind === 'yesNo') {
      const options = ['yes', 'no'].map((value) => ({ value, label: t(`intake.${value}`) }));
      return <RadioField key={q.name} {...field} options={[...options, unknown]} />;
    }
    if (q.kind === 'choice') {
      const options = (q.values ?? []).map((value) => ({ value, label: t(`${q.words}.${value}`) }));
      const choices = q.knowable === false ? options : [...options, unknown];
      return <SelectField key={q.name} {...field} options={choices} />;
    }
    const limit = { text: 60, state: 2, zip5: 5, hours: 6 }[q.kind];
    const inputMode = {
      text: undefined,
      state: undefined,
      zip5: 'numeric',
      hours: 'decimal',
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
