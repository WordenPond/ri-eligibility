import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Loaded } from '../components/Loaded';
import { Page } from '../components/Page';
import { longDate } from '../lib/format';
import {
  listApplications,
  PROGRAMS,
  type SsiApplicationPage,
  type MedicaidKind,
} from '../lib/ssiApplications';
import { NumberForm, Pager } from './OpenApplicationPage';

const PAGE_SIZE = 25;

type Decided = 'any' | 'yes' | 'no';

interface Filter {
  filedFrom: string;
  filedTo: string;
  decided: Decided;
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
    </fieldset>
  );
}

function Table({ found, base }: { found: SsiApplicationPage; base: string }) {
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
            <td className="py-2">
              <Link to={`${base}/${a.application_id}`} className="underline">
                {t('decide.open.submit')}
              </Link>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const NO_FILTER: Filter = { filedFrom: '', filedTo: '', decided: 'any' };

function List({ kind }: { kind: MedicaidKind }) {
  const { t } = useTranslation();
  const [page, setPage] = useState(1);
  const [filter, setFilter] = useState(NO_FILTER);
  const { filedFrom, filedTo, decided } = filter;
  const asked = {
    page,
    pageSize: PAGE_SIZE,
    filedFrom: filedFrom || undefined,
    filedTo: filedTo || undefined,
    decided: decided === 'any' ? undefined : decided === 'yes',
  };
  const query = usePrivateQuery(
    ['ssi-applications', kind, String(page), filedFrom, filedTo, decided],
    (token) => listApplications(kind, asked, token),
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
            <Table found={found} base={PROGRAMS[kind].path} />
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

/** Find an application of the program, by its number or in a list. */
export function SsiApplicationsPage({ kind }: { kind: MedicaidKind }) {
  const { t } = useTranslation();
  return (
    <Page title={t(`${kind}.list.title`)}>
      <Guard
        signedOut={t(`${kind}.list.signedOut`)}
        permission="person:read"
        noPermission={t('decide.open.noPermission')}
      >
        {(me) => (
          <>
            {me.permissions.includes('person:write') && (
              <p className="mb-6">
                <Link to={PROGRAMS[kind].apply} className="underline">
                  {t('ssi.list.apply')}
                </Link>
              </p>
            )}
            <NumberForm to={PROGRAMS[kind].path} />
            <h2 className="mb-4 text-xl font-bold">{t('decide.list.title')}</h2>
            <p className="mb-4">{t('decide.list.hint')}</p>
            <List kind={kind} />
          </>
        )}
      </Guard>
    </Page>
  );
}
