/** Online access (#20): docs/architecture/account-links.md. A worker who has checked who someone
 * is gives them, or their representative, a one-time code to see their records once signed in,
 * and ends that access. The code is shown once. */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { useAuth } from '../auth/useAuth';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
import { ConfirmButton } from '../components/ConfirmButton';
import { Loaded } from '../components/Loaded';
import {
  endLink,
  issueLink,
  listLinks,
  type AccountLink,
  type IssuedLink,
} from '../lib/accountLinks';
import { moment } from '../lib/format';
import { listRepresentatives, type Representative } from '../lib/representatives';
import { today } from '../intake/draft';

function holds(r: Representative, on: string) {
  return r.valid_from <= on && (r.valid_to === null || on < r.valid_to);
}

function Issued({ issued, onDone }: { issued: IssuedLink; onDone: () => void }) {
  const { t, i18n } = useTranslation();
  return (
    <div role="status" className="mb-4 border-l-8 border-rigov-blue-600 bg-slate-50 p-4">
      <p className="mb-2">{t('person.access.issued.code')}</p>
      <p className="mb-2 font-mono text-2xl" aria-label={issued.code.split('').join(' ')}>
        {issued.code}
      </p>
      <p className="mb-2">
        {t('person.access.issued.until', { when: moment(issued.expires_at, i18n.language) })}
      </p>
      <Button onClick={onDone}>{t('person.access.issued.done')}</Button>
    </div>
  );
}

function LinkItem({
  link,
  representatives,
  busy,
  onEnd,
}: {
  link: AccountLink;
  representatives: Representative[];
  busy: boolean;
  onEnd: () => void;
}) {
  const { t, i18n } = useTranslation();
  const who =
    link.kind === 'self'
      ? t('person.access.forThem')
      : t('person.access.forRepresentative', {
          name:
            representatives.find((r) => r.lineage_id === link.representative)?.name ??
            t('person.access.aRepresentative'),
        });
  const state = link.ended_at
    ? t('person.access.ended', { when: moment(link.ended_at, i18n.language) })
    : link.linked_at
      ? t('person.access.linked', { when: moment(link.linked_at, i18n.language) })
      : t('person.access.waiting', { when: moment(link.expires_at, i18n.language) });
  return (
    <li className="mb-2">
      {who}: {state}
      {!link.ended_at && (
        <>
          {' '}
          <ConfirmButton busy={busy} onConfirm={onEnd}>
            {t('person.access.end')}
          </ConfirmButton>
        </>
      )}
    </li>
  );
}

export function AccountLinks({ personId }: { personId: string }) {
  const { t } = useTranslation();
  const { user } = useAuth();
  const token = user?.access_token ?? '';
  const links = usePrivateQuery(['account-links', personId], (tk) => listLinks(personId, tk));
  const reps = usePrivateQuery(['representatives', personId], (tk) =>
    listRepresentatives(personId, tk),
  );
  const [issued, setIssued] = useState<IssuedLink | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  async function act(work: () => Promise<unknown>) {
    setBusy(true);
    setFailed(false);
    try {
      await work();
      void links.refetch();
    } catch {
      setFailed(true);
    }
    setBusy(false);
  }

  const representatives = reps.data?.representatives ?? [];
  const inForce = representatives.filter((r) => holds(r, today()));
  return (
    <>
      <p className="mb-2">{t('person.access.intro')}</p>
      {issued && <Issued issued={issued} onDone={() => setIssued(null)} />}
      {failed && (
        <p role="alert" className="mb-2 border-l-8 border-red-800 bg-red-50 p-4">
          {t('person.access.failed')}
        </p>
      )}
      <Loaded
        query={links}
        loading={t('person.access.loading')}
        problem={() => t('person.access.error')}
      >
        {({ links: found }) =>
          found.length === 0 ? (
            <p className="mb-2">{t('person.access.none')}</p>
          ) : (
            <ul className="mb-2 list-disc pl-6">
              {found.map((link) => (
                <LinkItem
                  key={link.link_id}
                  link={link}
                  representatives={representatives}
                  busy={busy}
                  onEnd={() => void act(() => endLink(personId, link.link_id, token))}
                />
              ))}
            </ul>
          )
        }
      </Loaded>
      <div className="flex flex-wrap gap-2">
        <Button
          busy={busy}
          onClick={() =>
            void act(async () => setIssued(await issueLink(personId, 'self', null, token)))
          }
        >
          {t('person.access.give')}
        </Button>
        {inForce.map((r) => (
          <Button
            key={r.lineage_id}
            busy={busy}
            onClick={() =>
              void act(async () =>
                setIssued(await issueLink(personId, 'representative', r.lineage_id, token)),
              )
            }
          >
            {t('person.access.giveRepresentative', { name: r.name })}
          </Button>
        ))}
      </div>
    </>
  );
}
