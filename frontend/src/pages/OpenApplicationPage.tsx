import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { Button } from '../components/Button';
import { Page } from '../components/Page';

const NUMBER = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

/** Opens an application that someone else entered, by the number the form gave them. */
function NumberForm() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [number, setNumber] = useState('');
  const [wrong, setWrong] = useState(false);

  function open(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const typed = number.trim();
    if (NUMBER.test(typed)) return void navigate(`/snap/applications/${typed}`);
    setWrong(true);
    document.getElementById('number')?.focus();
  }

  return (
    <form onSubmit={open} noValidate>
      <label htmlFor="number" className="mb-1 block font-semibold">
        {t('decide.number')}
      </label>
      <p id="number-hint" className="mb-1 text-sm text-slate-700">
        {t('decide.open.hint')}
      </p>
      {wrong && (
        <p id="number-error" className="mb-1 font-semibold text-red-800">
          {t('decide.open.wrong')}
        </p>
      )}
      <input
        id="number"
        className={`mb-4 block w-full max-w-md rounded border px-3 py-2 ${wrong ? 'border-2 border-red-800' : 'border-slate-500'}`}
        value={number}
        onChange={(e) => setNumber(e.target.value)}
        required
        autoComplete="off"
        spellCheck={false}
        aria-invalid={wrong}
        aria-describedby={wrong ? 'number-hint number-error' : 'number-hint'}
      />
      <Button primary type="submit">
        {t('decide.open.submit')}
      </Button>
    </form>
  );
}

export function OpenApplicationPage() {
  const { t } = useTranslation();
  return (
    <Page title={t('decide.open.title')}>
      <Guard
        signedOut={t('decide.signedOut')}
        permission="determination:create"
        noPermission={t('decide.noPermission')}
      >
        {() => <NumberForm />}
      </Guard>
    </Page>
  );
}
