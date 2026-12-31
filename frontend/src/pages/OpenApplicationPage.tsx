import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useNavigate } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
import { Loaded } from '../components/Loaded';
import { Page } from '../components/Page';
import { longDate } from '../lib/format';
import { listSnapApplications, type SnapApplicationPage } from '../lib/snapApplications';

const NUMBER = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const PAGE_SIZE = 25;

/** Opens an application that someone else entered, by the number the form gave them. `to` is the
 * path of the list of applications of its kind. Another kind of number has its own `words`. */
export function NumberForm({
  to = '/snap/applications',
  words,
}: {
  to?: string;
  words?: { label: string; hint: string; wrong: string; submit: string };
}) {
  const { t } = useTranslation();
  const say = words ?? {
    label: t('decide.number'),
    hint: t('decide.open.hint'),
    wrong: t('decide.open.wrong'),
    submit: t('decide.open.submit'),
  };
  const navigate = useNavigate();
  const [number, setNumber] = useState('');
  const [wrong, setWrong] = useState(false);

  function open(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const typed = number.trim();
    if (NUMBER.test(typed)) return void navigate(`${to}/${typed}`);
    setWrong(true);
    document.getElementById('number')?.focus();
  }

  return (
    <form onSubmit={open} noValidate className="mb-8">
      <label htmlFor="number" className="mb-1 block font-semibold">
        {say.label}
      </label>
      <p id="number-hint" className="mb-1 text-sm text-slate-700">
        {say.hint}
      </p>
      {wrong && (
        <p id="number-error" className="mb-1 font-semibold text-red-800">
          {say.wrong}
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
        {say.submit}
      </Button>
    </form>
  );
}

type Decided = 'any' | 'yes' | 'no';

interface Filter {
  filedFrom: string;
  filedTo: string;
  decided: Decided;
  /** The oldest first: for those not decided, the nearest day 30 first (#159). */
  oldestFirst: boolean;
}

function Filters({ filter, onChange }: { filter: Filter; onChange: (next: Filter) => void }) {
  const { t } = useTranslation();
  const set = (change: Partial<Filter>) => onChange({ ...filter, ...change });
  return (
    <fieldset className="mb-4 flex flex-wrap items-end gap-4">
      <legend className="mb-2 font-semibold">{t('decide.list.filter.title')}</legend>
      <div>
        <label htmlFor="filed-from" className="mb-1 block text-sm">
          {t('decide.list.filter.from')}
        </label>
        <input
          id="filed-from"
          type="date"
          className="rounded border border-slate-500 px-2 py-1"
          value={filter.filedFrom}
          onChange={(e) => set({ filedFrom: e.target.value })}
        />
      </div>
      <div>
        <label htmlFor="filed-to" className="mb-1 block text-sm">
          {t('decide.list.filter.to')}
        </label>
        <input
          id="filed-to"
          type="date"
          className="rounded border border-slate-500 px-2 py-1"
          value={filter.filedTo}
          onChange={(e) => set({ filedTo: e.target.value })}
        />
      </div>
      <div>
        <label htmlFor="decided" className="mb-1 block text-sm">
          {t('decide.list.filter.decided')}
        </label>
        <select
          id="decided"
          className="rounded border border-slate-500 px-2 py-1"
          value={filter.decided}
          onChange={(e) => set({ decided: e.target.value as Decided })}
        >
          <option value="any">{t('decide.list.filter.decidedAny')}</option>
          <option value="yes">{t('decide.list.filter.decidedYes')}</option>
          <option value="no">{t('decide.list.filter.decidedNo')}</option>
        </select>
      </div>
      <div>
        <label htmlFor="order" className="mb-1 block text-sm">
          {t('decide.list.filter.order')}
        </label>
        <select
          id="order"
          className="rounded border border-slate-500 px-2 py-1"
          value={filter.oldestFirst ? 'oldest' : 'newest'}
          onChange={(e) => set({ oldestFirst: e.target.value === 'oldest' })}
        >
          <option value="newest">{t('decide.list.filter.newest')}</option>
          <option value="oldest">{t('decide.list.filter.oldest')}</option>
        </select>
      </div>
    </fieldset>
  );
}

/** Today here, as YYYY-MM-DD. The application's page has the day in Rhode Island. */
function today(): string {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
}

/** Day 30 or day 60 of an application not decided yet, and whether it is past (#159). */
function Deadline({ date, decided }: { date: string | null; decided: boolean }) {
  const { t, i18n } = useTranslation();
  if (decided || !date) return null;
  return (
    <>
      {longDate(date, i18n.language)}
      {today() > date && <strong className="ml-2 text-red-800">{t('clock.past')}</strong>}
    </>
  );
}

function Table({ found }: { found: SnapApplicationPage }) {
  const { t, i18n } = useTranslation();
  if (found.applications.length === 0) return <p>{t('decide.list.none')}</p>;
  return (
    <table className="mb-4 w-full border-collapse text-left">
      <thead>
        <tr className="border-b border-slate-400">
          <th scope="col" className="py-2 pr-4">
            {t('decide.list.applicant')}
          </th>
          <th scope="col" className="py-2 pr-4">
            {t('decide.applied')}
          </th>
          <th scope="col" className="py-2 pr-4">
            {t('decide.list.status')}
          </th>
          <th scope="col" className="py-2 pr-4">
            {t('clock.decideBy')}
          </th>
          <th scope="col" className="py-2 pr-4">
            {t('clock.denyAfter')}
          </th>
          <th scope="col" className="py-2">
            <span className="sr-only">{t('decide.open.submit')}</span>
          </th>
        </tr>
      </thead>
      <tbody>
        {found.applications.map((a) => (
          <tr key={a.application_id} className="border-b border-slate-200">
            <td className="py-2 pr-4">
              {a.applicant_given_name} {a.applicant_family_name}
            </td>
            <td className="py-2 pr-4">{longDate(a.application_date, i18n.language)}</td>
            <td className="py-2 pr-4">
              {t(a.decided ? 'decide.list.decided' : 'decide.list.notDecided')}
            </td>
            <td className="py-2 pr-4">
              <Deadline date={a.decide_by} decided={a.decided} />
            </td>
            <td className="py-2 pr-4">
              <Deadline date={a.deny_after} decided={a.decided} />
            </td>
            <td className="py-2">
              <Link to={`/snap/applications/${a.application_id}`} className="underline">
                {t('decide.open.submit')}
              </Link>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function Pager({
  page,
  pageSize,
  total,
  onChange,
}: {
  page: number;
  pageSize: number;
  total: number;
  onChange: (page: number) => void;
}) {
  const { t } = useTranslation();
  const pages = Math.max(1, Math.ceil(total / pageSize));
  if (pages <= 1) return null;
  return (
    <nav aria-label={t('decide.list.pageNav')} className="flex items-center gap-4">
      {page > 1 && (
        <Button onClick={() => onChange(page - 1)} id="previous-page">
          {t('decide.list.previous')}
        </Button>
      )}
      <p aria-live="polite">{t('decide.list.pageOf', { page, pages })}</p>
      {page < pages && (
        <Button onClick={() => onChange(page + 1)} id="next-page">
          {t('decide.list.next')}
        </Button>
      )}
    </nav>
  );
}

const NO_FILTER: Filter = { filedFrom: '', filedTo: '', decided: 'any', oldestFirst: false };

function List() {
  const { t } = useTranslation();
  const [page, setPage] = useState(1);
  const [filter, setFilter] = useState(NO_FILTER);
  const { filedFrom, filedTo, decided, oldestFirst } = filter;

  const asked = {
    page,
    pageSize: PAGE_SIZE,
    filedFrom: filedFrom || undefined,
    filedTo: filedTo || undefined,
    decided: decided === 'any' ? undefined : decided === 'yes',
    oldestFirst: oldestFirst || undefined,
  };
  const query = usePrivateQuery(
    ['applications', String(page), filedFrom, filedTo, decided, String(oldestFirst)],
    (token) => listSnapApplications(asked, token),
  );

  function changeFilter(next: Filter) {
    setFilter(next);
    setPage(1);
  }

  return (
    <>
      <Filters filter={filter} onChange={changeFilter} />
      <Loaded
        query={query}
        loading={t('decide.list.loading')}
        problem={() => t('decide.list.error')}
      >
        {(found) => (
          <>
            <Table found={found} />
            <Pager
              page={found.page}
              pageSize={found.page_size}
              total={found.total}
              onChange={setPage}
            />
          </>
        )}
      </Loaded>
    </>
  );
}

export function OpenApplicationPage() {
  const { t } = useTranslation();
  return (
    <Page title={t('decide.open.title')}>
      <Guard
        signedOut={t('decide.open.signedOut')}
        permission="person:read"
        noPermission={t('decide.open.noPermission')}
      >
        {() => (
          <>
            <NumberForm />
            <h2 className="mb-4 text-xl font-bold">{t('decide.list.title')}</h2>
            <p className="mb-4">{t('decide.list.hint')}</p>
            <List />
          </>
        )}
      </Guard>
    </Page>
  );
}
