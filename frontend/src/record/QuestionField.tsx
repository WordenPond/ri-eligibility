/** One question of a request: its field, what is on record, and "nobody knows" as a choice. */
import type { ReactNode, RefObject } from 'react';

import { Button } from '../components/Button';
import {
  CheckField,
  ChecksField,
  RadioField,
  SelectField,
  TextField,
  type Option,
} from '../components/fields';
import { today } from '../intake/draft';
import { monthOf } from '../lib/format';
import type { Answers, RequestName } from '../lib/snapAnswers';
import { after, isOwner, itemsOf, refusedOfApplicant, UNKNOWN, type Draft } from './draft';
import { ADDRESS_LINES, ownersOf, type Question } from './questions';
import type { RecordWords } from './useRecordWords';

type Several = Extract<Question, { kind: 'several' }>;

export interface FieldContext {
  request: RequestName;
  /** Whom the request is about, or null for the household. */
  person: string | null;
  draft: Draft;
  set: (id: string, value: string) => void;
  answers: Answers;
  people: string[];
  words: RecordWords;
}

/** The hint of a question, with what is on record. */
function hintOf(question: Question, context: FieldContext): string | undefined {
  const { request, person, answers, words } = context;
  const given = answers[question.name];
  const known =
    given !== null && given !== undefined
      ? words.t('record.onRecord', { value: words.value(question, given) })
      : undefined;
  return [words.hint(request, question.name, person), known].filter(Boolean).join(' ') || undefined;
}

/**
 * The choice "nobody knows", as a list of it or of nothing. An answer on record that can only be
 * corrected doesn't offer it, since it would always be refused. One that was chosen stays visible.
 */
function unknownIn(question: Question, { draft, answers, words }: FieldContext): Option[] {
  const { name, clears, open = 'record.nobodyKnows' } = question;
  const isOffered = clears || (answers[name] ?? null) === null || draft[name] === UNKNOWN;
  return isOffered ? [{ value: UNKNOWN, label: words.t(open) }] : [];
}

/** A field to type in, with a box to say that nobody knows. */
function TypedField({ question, context }: { question: Question; context: FieldContext }) {
  const { request, draft, set, words } = context;
  const { name, kind } = question;
  const unknown = draft[name] === UNKNOWN;
  return (
    <div className="mb-4">
      <TextField
        id={name}
        label={words.label(request, name)}
        hint={hintOf(question, context)}
        type={kind === 'date' ? 'date' : 'text'}
        {...(kind !== 'date' && { inputMode: kind === 'count' ? 'numeric' : 'decimal' })}
        value={unknown ? '' : (draft[name] ?? '')}
        onChange={(value) => set(name, value)}
        required={false}
      />
      {unknownIn(question, context).map(({ value, label }) => (
        <CheckField
          key={value}
          id={`${name}.unknown`}
          label={
            <>
              {label}
              <span className="sr-only">: {words.label(request, name)}</span>
            </>
          }
          checked={unknown}
          onChange={(checked) => set(name, checked ? value : '')}
        />
      ))}
    </div>
  );
}

/** Asks whether there are any before asking which. "None" is an answer; "nobody knows" isn't. */
function ListField({
  question,
  context,
  words: key,
  children,
}: {
  question: Question;
  context: FieldContext;
  /** Where the words of the choices are. */
  words: string;
  children: (items: string[], change: (items: string[]) => void) => ReactNode;
}) {
  const { request, draft, set, answers, words } = context;
  const { name } = question;
  const items = `${name}.items`;
  function choose(value: string) {
    set(name, value);
    // The whole list is sent, so it starts from what is on record.
    const known = answers[name];
    if (value === 'some' && draft[items] === undefined && Array.isArray(known))
      set(items, known.join());
  }
  return (
    <>
      <RadioField
        id={name}
        label={words.label(request, name)}
        hint={hintOf(question, context)}
        value={draft[name] ?? ''}
        onChange={choose}
        options={[
          { value: 'some', label: words.t(`${key}.some`) },
          { value: 'none', label: words.t(`${key}.none`) },
          ...unknownIn(question, context),
        ]}
        required={false}
      />
      {draft[name] === 'some' && (
        <fieldset className="mb-4 rounded border border-slate-400 p-4">
          <legend className="px-1 font-semibold">{words.t(`${key}.which`)}</legend>
          {children(itemsOf(draft[items]), (next) => set(items, next.join()))}
        </fieldset>
      )}
    </>
  );
}

function SeveralField({ question, context }: { question: Several; context: FieldContext }) {
  const { name, values } = question;
  return (
    <ListField
      question={question}
      context={context}
      words={`record.several.${name === 'disqualifications' ? 'matches' : 'other'}`}
    >
      {(items, change) =>
        values.map((value) => (
          <CheckField
            key={value}
            id={`${name}.${value}`}
            label={context.words.t(`${question.words}.${value}`)}
            checked={items.includes(value)}
            onChange={(checked) =>
              change(values.filter((v) => (v === value ? checked : items.includes(v))))
            }
          />
        ))
      }
    </ListField>
  );
}

const MONTHS = 48;

/** The first days of this month and the ones before it, newest first. */
function recentMonths(now = today()): string[] {
  const last = Number(now.slice(0, 4)) * 12 + Number(now.slice(5, 7)) - 1;
  return Array.from({ length: MONTHS }, (_, i) => {
    const month = last - i;
    return `${Math.floor(month / 12)}-${String((month % 12) + 1).padStart(2, '0')}-01`;
  });
}

function MonthsField({ question, context }: { question: Question; context: FieldContext }) {
  const { t, language } = context.words;
  const month = (iso: string) => monthOf(iso, language);
  const add = `${question.name}.add`;
  return (
    <ListField question={question} context={context} words="record.months">
      {(items, change) => (
        <>
          <ul aria-live="polite" className="mb-2">
            {items.map((iso) => (
              <li key={iso} className="mb-2 flex items-center gap-4">
                {month(iso)}
                <Button
                  onClick={() => {
                    change(items.filter((i) => i !== iso));
                    document.getElementById(add)?.focus();
                  }}
                >
                  {t('intake.remove', { row: month(iso) })}
                </Button>
              </li>
            ))}
          </ul>
          <SelectField
            id={add}
            label={t('record.months.add')}
            value=""
            onChange={(iso) => change([...items, iso].sort())}
            options={recentMonths()
              .filter((iso) => !items.includes(iso))
              .map((iso) => ({ value: iso, label: month(iso) }))}
          />
        </>
      )}
    </ListField>
  );
}

function AddressField({ question, context }: { question: Question; context: FieldContext }) {
  const { draft, set, answers, words } = context;
  return (
    <fieldset className="mb-4 rounded border border-slate-400 p-4">
      <legend className="px-1 font-semibold">{words.label('home', 'address')}</legend>
      {!!answers.address && (
        <p className="mb-2 text-sm text-slate-700">{hintOf(question, context)}</p>
      )}
      {ADDRESS_LINES.map((line) => (
        <TextField
          key={line}
          id={`address.${line}`}
          label={words.t(`record.address.${line}`)}
          value={draft[`address.${line}`] ?? ''}
          onChange={(value) => set(`address.${line}`, value)}
          {...(line === 'state' && { maxLength: 2 })}
          {...(line === 'zip5' && { maxLength: 5, inputMode: 'numeric' as const })}
          required={false}
        />
      ))}
    </fieldset>
  );
}

function OwnersField({ question, context }: { question: Question; context: FieldContext }) {
  const { draft, set, answers, people, words } = context;
  const owners = ownersOf(answers.owners);
  return (
    <fieldset className="mb-4 rounded border border-slate-400 p-4">
      <legend className="px-1 font-semibold">{words.label('resources', 'owners')}</legend>
      <p className="mb-2 text-sm text-slate-700">{hintOf(question, context)}</p>
      {people.map((person) => {
        const id = `owners.${person}`;
        const name = words.person(person);
        return (
          <div key={person} className="mb-2">
            <CheckField
              id={id}
              label={words.t('record.owners.owns', { name })}
              checked={isOwner(draft, owners, person)}
              onChange={(checked) => set(id, checked ? 'yes' : 'no')}
            />
            {isOwner(draft, owners, person) && (
              <div className="ml-7">
                <TextField
                  id={`${id}.share`}
                  label={words.t('record.owners.share', { name })}
                  hint={words.t('record.owners.shareHint')}
                  inputMode="decimal"
                  value={draft[`${id}.share`] ?? ''}
                  onChange={(value) => set(`${id}.share`, value)}
                  required={false}
                />
                <RadioField
                  id={`${id}.can_access`}
                  label={words.t('record.owners.access', { name })}
                  hint={words.t('record.owners.accessHint')}
                  value={draft[`${id}.can_access`] ?? ''}
                  onChange={(value) => set(`${id}.can_access`, value)}
                  options={(['yes', 'no'] as const).map((value) => ({
                    value,
                    label: words.t(`intake.${value}`),
                  }))}
                  required={false}
                />
              </div>
            )}
          </div>
        );
      })}
    </fieldset>
  );
}

/**
 * The number goes from the field into the request. It is never in React state, so no render, error
 * or developer tool holds it, and the form empties the field as soon as it is sent.
 */
function SsnField({
  context,
  number,
}: {
  context: FieldContext;
  number: RefObject<HTMLInputElement | null>;
}) {
  const { draft, set, answers, words } = context;
  const { t } = words;
  const status = typeof answers.status === 'string' ? answers.status : null;
  const known = answers.on_file ? t('record.onFile') : status && t(`record.ssnStatus.${status}`);
  return (
    <>
      <RadioField
        id="number"
        label={words.label('ssn', 'number')}
        hint={known ? t('record.onRecord', { value: known }) : undefined}
        value={draft.number ?? ''}
        onChange={(value) => set('number', value)}
        options={[
          { value: 'yes', label: t('intake.yes') },
          { value: 'no', label: t('intake.no') },
          { value: UNKNOWN, label: t('record.nobodyKnows') },
        ]}
        required={false}
      />
      {draft.number === 'yes' && (
        <TextField
          id="ssn"
          ref={number}
          label={words.label('ssn', 'ssn')}
          hint={words.hint('ssn', 'ssn')}
          inputMode="numeric"
          maxLength={11}
        />
      )}
      {draft.number === 'no' && (
        <SelectField
          id="status"
          label={words.label('ssn', 'status')}
          hint={words.hint('ssn', 'status')}
          value={draft.status ?? ''}
          onChange={(value) => set('status', value)}
          options={['applied', 'good_cause', 'refused'].map((value) => ({
            value,
            label: t(`record.ssnStatus.${value}`),
          }))}
        />
      )}
    </>
  );
}

export function QuestionField({
  question,
  context,
  number,
}: {
  question: Question;
  context: FieldContext;
  number: RefObject<HTMLInputElement | null>;
}) {
  const { request, person, draft, set, answers, people, words } = context;
  const { name, kind } = question;
  const { t } = words;
  const unknown = unknownIn(question, context);
  const field = {
    id: name,
    label: words.label(request, name, person),
    hint: hintOf(question, context),
    value: draft[name] ?? '',
    onChange: (value: string) => set(name, value),
    required: false,
  };
  switch (kind) {
    case 'yesNo':
    case 'onlyYes': {
      const refused = person === words.applicant ? refusedOfApplicant(request, answers) : null;
      const offered = kind === 'yesNo' ? (['yes', 'no'] as const) : (['yes'] as const);
      // One that was chosen before the records were read again stays visible.
      const left = offered.filter((value) => value !== refused || draft[name] === value);
      const options = left.map((value) => ({ value, label: t(`intake.${value}`) }));
      return <RadioField {...field} options={[...options, ...unknown]} />;
    }
    case 'choice': {
      const values = question.offered
        ? question.offered(after(request, draft, answers))
        : question.values;
      return (
        <SelectField
          {...field}
          options={[
            ...values.map((v) => ({ value: v, label: t(`${question.words}.${v}`) })),
            ...unknown,
          ]}
        />
      );
    }
    case 'checks': {
      // All of them are sent, so it starts from what is on record.
      const known = answers[name];
      return (
        <ChecksField
          {...field}
          value={draft[name] ?? (Array.isArray(known) ? known.join() : '')}
          options={[
            ...question.values.map((v) => ({ value: v, label: t(`${question.words}.${v}`) })),
            ...unknown,
          ]}
          alone={[...question.alone, UNKNOWN]}
        />
      );
    }
    case 'person': {
      const options = people.map((id) => ({ value: id, label: words.person(id) }));
      return (
        <SelectField {...field} options={question.clears ? [...options, ...unknown] : options} />
      );
    }
    case 'dateOrNone':
      return (
        <>
          <RadioField
            {...field}
            options={[
              { value: 'date', label: t('record.sinceDate') },
              { value: 'none', label: t('record.noDate') },
              ...unknown,
            ]}
          />
          {draft[name] === 'date' && (
            <TextField
              id={`${name}.date`}
              type="date"
              label={t('record.sinceWhen')}
              value={draft[`${name}.date`] ?? ''}
              onChange={(value) => set(`${name}.date`, value)}
            />
          )}
        </>
      );
    case 'several':
      return <SeveralField question={question} context={context} />;
    case 'months':
      return <MonthsField question={question} context={context} />;
    case 'address':
      return <AddressField question={question} context={context} />;
    case 'owners':
      return <OwnersField question={question} context={context} />;
    case 'ssn':
      return <SsnField context={context} number={number} />;
    default:
      return <TypedField question={question} context={context} />;
  }
}
