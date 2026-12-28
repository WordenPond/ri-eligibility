import { useTranslation } from 'react-i18next';

import { monthOf } from '../lib/format';

/** One of the months an application can be decided or checked for; empty is the month of
 * application. */
export function MonthSelect({
  id,
  label,
  hint,
  applied,
  months,
  value,
  onChange,
}: {
  id: string;
  label: string;
  hint: string;
  /** The application date. */
  applied: string;
  months: string[];
  value: string;
  onChange: (first: string) => void;
}) {
  const { t, i18n } = useTranslation();
  return (
    <div className="mb-6">
      <label htmlFor={id} className="font-semibold">
        {label}
      </label>
      <select
        id={id}
        className="mt-1 block rounded border border-slate-500 bg-white p-2"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        aria-describedby={`${id}-hint`}
      >
        <option value="">
          {t('ssi.decide.month.application', { month: monthOf(applied, i18n.language) })}
        </option>
        {months.map((first) => (
          <option key={first} value={first}>
            {monthOf(first, i18n.language)}
          </option>
        ))}
      </select>
      <p id={`${id}-hint`} className="mt-1 text-sm text-slate-700">
        {hint}
      </p>
    </div>
  );
}
