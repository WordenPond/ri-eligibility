/** Who touched a person's record, and why, for auditors and supervisors (#19, #48). Neither the
 * person's name nor any value is shown. The API records each page read about the person.
 * docs/architecture/audit-log.md */
import { useTranslation } from 'react-i18next';
import { Link, useParams, useSearchParams } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { EventOutcome, EventWhat, EventWhy } from '../components/AuditEvent';
import { Loaded } from '../components/Loaded';
import { Page } from '../components/Page';
import { Table } from '../components/Table';
import {
  AUDIT_READ,
  getAccessHistory,
  type AccessEvent,
  type AccessHistory,
} from '../lib/accessHistory';
import { moment } from '../lib/format';
import { NumberForm } from './OpenApplicationPage';

const CELL = 'py-2 pr-4 align-top';

/** Staff by username. Anyone else by what they are and the id the log has for them. */
function Who({ event }: { event: AccessEvent }) {
  const { t } = useTranslation();
  if (event.username) return <>{event.username}</>;
  return (
    <>
      {t(`accessHistory.actors.${event.actor_type}`)}
      <br />
      <code className="break-all text-sm">{event.actor_id}</code>
    </>
  );
}

function Event({ event }: { event: AccessEvent }) {
  const { t, i18n } = useTranslation();
  return (
    <tr className="border-b border-slate-200">
      <td className={CELL}>{moment(event.occurred_at, i18n.language)}</td>
      <td className={CELL}>
        <Who event={event} />
      </td>
      <td className={CELL}>
        <EventWhat event={event} />
        {event.fields.length > 0 && (
          <>
            <br />
            <span className="text-sm">
              {t('accessHistory.fields')} <code>{event.fields.join(', ')}</code>
            </span>
          </>
        )}
      </td>
      <td className={CELL}>
        <EventWhy event={event} />
      </td>
      <td className={CELL}>
        <EventOutcome outcome={event.outcome} />
      </td>
    </tr>
  );
}

function History({ found, paged }: { found: AccessHistory; paged: boolean }) {
  const { t } = useTranslation();
  const base = `/access-history/${found.person_id}`;
  return (
    <>
      <dl className="mb-4">
        <dt className="font-semibold">{t('person.number')}</dt>
        <dd className="mb-2">{found.person_id}</dd>
        {found.merged_person_ids.length > 0 && (
          <>
            <dt className="font-semibold">{t('accessHistory.merged')}</dt>
            {found.merged_person_ids.map((id) => (
              <dd key={id}>{id}</dd>
            ))}
          </>
        )}
      </dl>
      <p className="mb-4">{t('accessHistory.intro')}</p>
      {found.events.length === 0 ? (
        <p>{t(paged ? 'accessHistory.noOlder' : 'accessHistory.none')}</p>
      ) : (
        <Table
          caption={t('accessHistory.title')}
          headings={[
            t('supervisor.events.when'),
            t('accessHistory.who'),
            t('supervisor.events.what'),
            t('supervisor.events.why'),
            t('supervisor.events.outcome'),
          ]}
          rows={found.events.map((event) => (
            <Event key={event.event_id} event={event} />
          ))}
        />
      )}
      <p className="mt-4 flex flex-wrap gap-4">
        {paged && (
          <Link to={base} className="underline">
            {t('accessHistory.newest')}
          </Link>
        )}
        {found.next_before !== null && (
          <Link to={`${base}?before=${found.next_before}`} className="underline">
            {t('accessHistory.older')}
          </Link>
        )}
        <Link to="/access-history" className="underline">
          {t('accessHistory.another')}
        </Link>
      </p>
    </>
  );
}

function LoadHistory({ personId }: { personId: string }) {
  const { t } = useTranslation();
  const [params] = useSearchParams();
  const before = params.get('before');
  const query = usePrivateQuery(['access-history', personId, before ?? ''], (token) =>
    getAccessHistory(personId, before, token),
  );
  const problem = (status: number) =>
    t(
      { 403: 'accessHistory.noPermission', 422: 'accessHistory.wrong' }[status] ??
        'accessHistory.error',
    );
  return (
    <Loaded query={query} loading={t('accessHistory.loading')} problem={problem}>
      {(found) => <History found={found} paged={before !== null} />}
    </Loaded>
  );
}

/** Asks for a person's number, or shows the history of the one in the address. */
export function AccessHistoryPage() {
  const { t } = useTranslation();
  const { personId } = useParams();
  return (
    <Page title={t('accessHistory.title')}>
      <Guard
        signedOut={t('accessHistory.signedOut')}
        permission={AUDIT_READ}
        noPermission={t('accessHistory.noPermission')}
      >
        {() =>
          personId ? (
            <LoadHistory personId={personId} />
          ) : (
            <NumberForm
              to="/access-history"
              words={{
                label: t('person.number'),
                hint: t('accessHistory.hint'),
                wrong: t('accessHistory.wrong'),
                submit: t('accessHistory.open'),
              }}
            />
          )
        }
      </Guard>
    </Page>
  );
}
