/** What every form here has: a heading, what is wrong, the fields, and the buttons. */
import { useEffect, type FormEvent, type ReactNode } from 'react';

import { Button } from '../components/Button';
import { FieldErrors, type FieldProblem } from '../components/fieldErrors';
import { fieldOf } from './errors';
import type { RecordWords } from './useRecordWords';
import type { Wrong } from './useSending';

const SUMMARY = 'error-summary';
const HEADING = 'form-heading';

/** The ids in a form. Errors can only lead to a field that is there. */
const isShown = (id: string) => document.getElementById(id) !== null;

export function FormFrame({
  title,
  wrong,
  sending,
  words,
  labelOf,
  owners = [],
  submit,
  onSubmit,
  onCancel,
  wayOut,
  children,
}: {
  title: string;
  wrong: Wrong;
  sending: boolean;
  words: RecordWords;
  /** The question that a field belongs to. */
  labelOf: (id: string) => string | undefined;
  /** The people in the list of owners that was sent, which an error counts. */
  owners?: string[];
  submit: string;
  onSubmit: () => void;
  onCancel: () => void;
  /** What can be done about what is wrong, when that isn't to correct a field. */
  wayOut?: ReactNode;
  children: ReactNode;
}) {
  const { t, i18n } = words;
  const { failure, issues, problems } = wrong;
  const errors: FieldProblem[] = [
    ...problems.map(({ id, code }) => ({ id, text: t(`record.errors.${code}`) })),
    ...issues.map((issue) => {
      const key = `record.refused.${issue.type}`;
      const id = fieldOf(issue, isShown, owners);
      // An error that has no words yet is shown as the API says it, so that none is ever lost.
      return i18n.exists(key)
        ? { id, text: t(key) }
        : { id, text: t('record.refused.other'), detail: issue.msg };
    }),
  ];
  const failed = errors.length > 0 || failure !== null;

  useEffect(() => document.getElementById(HEADING)?.focus(), []);
  useEffect(() => {
    if (wrong.failure || wrong.problems.length) document.getElementById(SUMMARY)?.focus();
  }, [wrong]);

  function send(event: FormEvent) {
    event.preventDefault();
    if (!sending) onSubmit();
  }

  return (
    <form
      noValidate
      autoComplete="off"
      onSubmit={send}
      aria-labelledby={HEADING}
      className="mb-8 rounded border-2 border-slate-400 p-4"
    >
      <h2 id={HEADING} tabIndex={-1} className="mb-4 text-xl font-bold">
        {title}
      </h2>
      {failed && (
        <div
          id={SUMMARY}
          role="alert"
          tabIndex={-1}
          className="mb-6 rounded border-2 border-red-800 p-4"
        >
          <h3 className="mb-2 text-lg font-semibold">
            {t(failure ? `record.failure.${failure}` : 'intake.errors.title')}
          </h3>
          <ul className="list-disc pl-6">
            {errors.map(({ id, text, detail }, i) => {
              const label = id && labelOf(id);
              const message = label ? `${label}: ${text}` : text;
              return (
                <li key={i}>
                  {id ? (
                    <a
                      href={`#${id}`}
                      className="text-red-800 underline"
                      onClick={(event) => {
                        event.preventDefault();
                        const field = document.getElementById(id);
                        field?.closest('details')?.setAttribute('open', '');
                        field?.focus();
                      }}
                    >
                      {message}
                    </a>
                  ) : (
                    message
                  )}{' '}
                  {detail && <span lang="en">{detail}</span>}
                </li>
              );
            })}
          </ul>
          {wayOut}
        </div>
      )}
      <FieldErrors.Provider value={errors}>{children}</FieldErrors.Provider>
      <div className="flex flex-wrap gap-4">
        <Button primary type="submit" busy={sending}>
          {submit}
        </Button>
        <Button busy={sending} onClick={onCancel}>
          {t('record.cancel')}
        </Button>
      </div>
      <p role="status" className="mt-4">
        {sending && t('record.sending')}
      </p>
    </form>
  );
}
