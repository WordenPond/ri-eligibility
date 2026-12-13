/** Accessible form fields: visible label, hint and error, all tied to the input. */
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import type { YesNo } from './draft';
import { useIntake } from './useIntake';

const INPUT = 'block w-full max-w-md rounded border px-3 py-2';
const border = (invalid: boolean) => (invalid ? 'border-2 border-red-800' : 'border-slate-500');

function useFieldError(id: string) {
  const { errors } = useIntake();
  return errors.find((e) => e.id === id);
}

function FieldMessages({ id, hint }: { id: string; hint?: string }) {
  const { t } = useTranslation();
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
          {t(`intake.errors.${error.code}`)} {error.detail && <span lang="en">{error.detail}</span>}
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
  ...rest
}: FieldProps & { type?: 'text' | 'date'; maxLength?: number; inputMode?: 'decimal' }) {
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
        onChange={(e) => onChange(e.target.value)}
        required
        autoComplete="off"
        spellCheck={false}
        aria-invalid={invalid}
        aria-describedby={describedBy}
        {...rest}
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
}: FieldProps & { options: Option[] }) {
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
        required
        autoComplete="off"
        aria-invalid={invalid}
        aria-describedby={describedBy}
      >
        <option value="" disabled>
          {t('intake.choose')}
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

/** A yes/no question. The first answer carries the field's id, so errors can move focus to it. */
export function YesNoField({
  id,
  label,
  hint,
  value,
  onChange,
}: Omit<FieldProps, 'onChange'> & { onChange: (value: YesNo) => void }) {
  const { t } = useTranslation();
  const { invalid, describedBy } = useDescription(id, hint);
  return (
    <div
      className="mb-4"
      role="radiogroup"
      aria-labelledby={`${id}-label`}
      aria-required="true"
      aria-invalid={invalid}
      aria-describedby={describedBy}
    >
      <p id={`${id}-label`} className="mb-1 font-semibold">
        {label}
      </p>
      <FieldMessages id={id} hint={hint} />
      <div className="flex gap-6">
        {(['yes', 'no'] as const).map((answer) => {
          const answerId = answer === 'yes' ? id : `${id}-no`;
          return (
            <div key={answer} className="flex items-center gap-2 py-1">
              <input
                id={answerId}
                type="radio"
                name={id}
                className="size-5"
                checked={value === answer}
                onChange={() => onChange(answer)}
              />
              <label htmlFor={answerId}>{t(`intake.${answer}`)}</label>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function Button({
  children,
  onClick,
  primary = false,
  type = 'button',
  id,
  busy = false,
}: {
  children: ReactNode;
  onClick?: () => void;
  primary?: boolean;
  type?: 'button' | 'submit';
  id?: string;
  /** Announced as unavailable but still focusable, so focus isn't lost while submitting. */
  busy?: boolean;
}) {
  const look = primary ? 'bg-blue-800 text-white' : 'border border-slate-500 bg-white';
  return (
    <button
      id={id}
      type={type}
      className={`rounded px-4 py-2 aria-disabled:opacity-60 ${look}`}
      aria-disabled={busy || undefined}
      onClick={busy ? undefined : onClick}
    >
      {children}
    </button>
  );
}
