/** Accessible form fields: visible label, hint and error, all tied to the input. */
import type { ReactNode, Ref } from 'react';
import { useTranslation } from 'react-i18next';

import type { YesNo } from '../intake/draft';
import { useFieldError } from './fieldErrors';

const INPUT = 'block w-full max-w-md rounded border px-3 py-2';
const border = (invalid: boolean) => (invalid ? 'border-2 border-red-800' : 'border-slate-500');

function FieldMessages({ id, hint }: { id: string; hint?: string }) {
  const error = useFieldError(id);
  return (
    <>
      {hint && (
        <p id={`${id}-hint`} className="mb-1 text-sm text-slate-700">
          {hint}
        </p>
      )}
      {error && (
        <p id={`${id}-error`} className="mb-1 font-semibold text-red-800">
          {error.text} {error.detail && <span lang="en">{error.detail}</span>}
        </p>
      )}
    </>
  );
}

function useDescription(id: string, hint?: string) {
  const invalid = !!useFieldError(id);
  const describedBy = [hint && `${id}-hint`, invalid && `${id}-error`].filter(Boolean).join(' ');
  return { invalid, describedBy: describedBy || undefined };
}

interface FieldProps {
  id: string;
  label: string;
  hint?: string;
  value: string;
  onChange: (value: string) => void;
  /** Whether an answer is needed. One that can be left open says so in its hint. */
  required?: boolean;
}

// Autocomplete and spellcheck are off because a browser may store what is typed, or send it to a
// spelling service.
export function TextField({
  id,
  label,
  hint,
  value,
  onChange,
  type = 'text',
  required = true,
  ...rest
}: Omit<FieldProps, 'value' | 'onChange'> & {
  /** Left out for a field that React doesn't hold: whoever has the `ref` reads it. */
  value?: string;
  onChange?: (value: string) => void;
  ref?: Ref<HTMLInputElement>;
  type?: 'text' | 'date' | 'time';
  maxLength?: number;
  inputMode?: 'decimal' | 'numeric' | 'tel';
}) {
  const { invalid, describedBy } = useDescription(id, hint);
  return (
    <div className="mb-4">
      <label htmlFor={id} className="mb-1 block font-semibold">
        {label}
      </label>
      <FieldMessages id={id} hint={hint} />
      <input
        id={id}
        type={type}
        className={`${INPUT} ${border(invalid)}`}
        value={value}
        onChange={onChange && ((e) => onChange(e.target.value))}
        required={required}
        autoComplete="off"
        spellCheck={false}
        aria-invalid={invalid}
        aria-describedby={describedBy}
        {...rest}
      />
    </div>
  );
}

/** Several lines of text. `lang`: the language it is written in, when not the page's. */
export function TextAreaField({
  id,
  label,
  hint,
  value,
  onChange,
  lang,
}: Omit<FieldProps, 'required'> & { lang?: string }) {
  const { invalid, describedBy } = useDescription(id, hint);
  return (
    <div className="mb-4">
      <label htmlFor={id} className="mb-1 block font-semibold">
        {label}
      </label>
      <FieldMessages id={id} hint={hint} />
      <textarea
        id={id}
        rows={4}
        lang={lang}
        className={`block w-full max-w-3xl rounded border px-3 py-2 ${border(invalid)}`}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        required
        autoComplete="off"
        spellCheck={false}
        aria-invalid={invalid}
        aria-describedby={describedBy}
      />
    </div>
  );
}

export interface Option {
  value: string;
  label: string;
}

export function SelectField({
  id,
  label,
  hint,
  value,
  onChange,
  options,
  required = true,
  blank,
}: FieldProps & {
  options: Option[];
  /** What the empty choice says, when it means more than "leave open". */
  blank?: string;
}) {
  const { t } = useTranslation();
  const { invalid, describedBy } = useDescription(id, hint);
  return (
    <div className="mb-4">
      <label htmlFor={id} className="mb-1 block font-semibold">
        {label}
      </label>
      <FieldMessages id={id} hint={hint} />
      <select
        id={id}
        className={`${INPUT} bg-white ${border(invalid)}`}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        required={required}
        autoComplete="off"
        aria-invalid={invalid}
        aria-describedby={describedBy}
      >
        <option value="" disabled={required}>
          {blank ?? t(required ? 'intake.choose' : 'record.leaveOpen')}
        </option>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </div>
  );
}

/** One of a few answers, all in view. The first carries the field's id, so errors can focus it. */
export function RadioField({
  id,
  label,
  hint,
  value,
  onChange,
  options,
  required = true,
}: FieldProps & { options: Option[] }) {
  const { t } = useTranslation();
  const { invalid, describedBy } = useDescription(id, hint);
  return (
    <div
      className="mb-4"
      role="radiogroup"
      aria-labelledby={`${id}-label`}
      aria-required={required}
      aria-invalid={invalid}
      aria-describedby={describedBy}
    >
      <p id={`${id}-label`} className="mb-1 font-semibold">
        {label}
      </p>
      <FieldMessages id={id} hint={hint} />
      <div className="flex flex-wrap gap-x-6">
        {options.map((answer, i) => {
          const answerId = i === 0 ? id : `${id}-${answer.value}`;
          return (
            <div key={answer.value} className="flex items-center gap-2 py-1">
              <input
                id={answerId}
                type="radio"
                name={id}
                className="size-5"
                checked={value === answer.value}
                onChange={() => onChange(answer.value)}
              />
              <label htmlFor={answerId}>{answer.label}</label>
            </div>
          );
        })}
        {!required && value && (
          <button
            type="button"
            className="py-1 text-sm underline"
            onClick={() => {
              onChange('');
              document.getElementById(id)?.focus();
            }}
          >
            {t('record.undo')}
            <span className="sr-only">: {label}</span>
          </button>
        )}
      </div>
    </div>
  );
}

/** Any of several answers, or none: a group of boxes. Choosing one that stands `alone` clears the
 * others, and choosing another clears it. The first carries the field's id, so errors can focus it. */
export function ManyField({
  id,
  label,
  hint,
  values,
  onChange,
  options,
  alone = [],
}: Omit<FieldProps, 'value' | 'onChange'> & {
  values: string[];
  onChange: (values: string[]) => void;
  options: Option[];
  alone?: readonly string[];
}) {
  const { invalid, describedBy } = useDescription(id, hint);
  const goTogether = (a: string, b: string) => a === b || !(alone.includes(a) || alone.includes(b));
  return (
    <fieldset className="mb-4" aria-invalid={invalid} aria-describedby={describedBy}>
      <legend className="mb-1 font-semibold">{label}</legend>
      <FieldMessages id={id} hint={hint} />
      {options.map((answer, i) => {
        const answerId = i === 0 ? id : `${id}-${answer.value}`;
        const checked = values.includes(answer.value);
        return (
          <div key={answer.value} className="flex items-center gap-2 py-1">
            <input
              id={answerId}
              type="checkbox"
              className="size-5 shrink-0"
              checked={checked}
              onChange={() =>
                onChange(
                  checked
                    ? values.filter((v) => v !== answer.value)
                    : options
                        .map((o) => o.value)
                        .filter((v) => v === answer.value || values.includes(v))
                        .filter((v) => goTogether(v, answer.value)),
                )
              }
            />
            <label htmlFor={answerId}>{answer.label}</label>
          </div>
        );
      })}
    </fieldset>
  );
}

/** A yes/no question. */
export function YesNoField({
  onChange,
  ...field
}: Omit<FieldProps, 'onChange'> & { onChange: (value: YesNo) => void }) {
  const { t } = useTranslation();
  const options = (['yes', 'no'] as const).map((value) => ({ value, label: t(`intake.${value}`) }));
  return <RadioField {...field} options={options} onChange={(value) => onChange(value as YesNo)} />;
}

export function CheckField({
  id,
  label,
  checked,
  onChange,
}: {
  id: string;
  label: ReactNode;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  const { invalid, describedBy } = useDescription(id);
  return (
    <div className="mb-2">
      <FieldMessages id={id} />
      <div className="flex items-center gap-2">
        <input
          id={id}
          type="checkbox"
          className="size-5 shrink-0"
          checked={checked}
          onChange={(e) => onChange(e.target.checked)}
          aria-invalid={invalid}
          aria-describedby={describedBy}
        />
        <label htmlFor={id}>{label}</label>
      </div>
    </div>
  );
}
