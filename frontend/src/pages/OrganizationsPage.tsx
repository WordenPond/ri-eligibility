/** Organizations and who belongs to them (#20): the navigator and counselor agencies whose members
 * share the applications they save to finish later. For account administrators only
 * (`account:manage`), who see no case data here: an organization, and the sign-in names of the
 * people in it. */
import { useState, type FormEvent, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useParams } from 'react-router-dom';

import { Guard } from '../auth/Guard';
import { useAuth } from '../auth/useAuth';
import { usePrivateQuery } from '../auth/usePrivateQuery';
import { Button } from '../components/Button';
import { FieldErrors, type FieldProblem } from '../components/fieldErrors';
import { TextField } from '../components/fields';
import { Loaded } from '../components/Loaded';
import { Page } from '../components/Page';
import { useFocusRequest } from '../components/useFocusRequest';
import { ApiError, type ApiIssue } from '../lib/api';
import { moment } from '../lib/format';
import {
  addMember,
  createOrganization,
  deactivateOrganization,
  endMembership,
  findUsers,
  listMembers,
  listOrganizations,
  renameOrganization,
  type KnownUser,
  type Member,
  type Organization,
} from '../lib/organizations';

const PERMISSION = 'account:manage';
const LIST = '/admin/organizations';
const DONE = 'orgs-done';
const PROBLEM = 'orgs-problem';

const issuesOf = (error: unknown): ApiIssue[] => (error instanceof ApiError ? error.issues : []);
const statusOf = (error: unknown): number => (error instanceof ApiError ? error.status : 0);

/** The page around either view: signed in, and allowed to manage organizations. */
function Admin({ title, children }: { title: string; children: () => ReactNode }) {
  const { t } = useTranslation();
  return (
    <Page title={title}>
      <Guard
        signedOut={t('orgs.signedOut')}
        permission={PERMISSION}
        noPermission={t('orgs.noPermission')}
      >
        {children}
      </Guard>
    </Page>
  );
}

/** What happened last: said in a live region, and focused so it is heard after a button. */
function useOutcome() {
  const focus = useFocusRequest();
  const [done, setDone] = useState<string | null>(null);
  const [problem, setProblem] = useState<ReactNode>(null);
  return {
    done,
    problem,
    said: (text: string) => {
      setProblem(null);
      setDone(text);
      focus(DONE);
    },
    refused: (text: ReactNode) => {
      setDone(null);
      setProblem(text);
      focus(PROBLEM);
    },
    clear: () => {
      setDone(null);
      setProblem(null);
    },
  };
}

function Outcome({ outcome }: { outcome: ReturnType<typeof useOutcome> }) {
  return (
    <>
      <p id={DONE} role="status" tabIndex={-1} className="mb-4">
        {outcome.done}
      </p>
      {outcome.problem && (
        <p id={PROBLEM} role="alert" tabIndex={-1} className="mb-4 font-semibold text-red-800">
          {outcome.problem}
        </p>
      )}
    </>
  );
}

function Status({ org }: { org: Organization }) {
  const { t, i18n } = useTranslation();
  // A deactivated one always says when.
  return org.active || !org.deactivated_at
    ? t('orgs.active')
    : t('orgs.deactivatedOn', { when: moment(org.deactivated_at, i18n.language) });
}

// -- the list, and adding one ------------------------------------------------------------

function AddOrganization({ onAdded }: { onAdded: (org: Organization) => void }) {
  const { t } = useTranslation();
  const { user } = useAuth();
  const focus = useFocusRequest();
  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [problems, setProblems] = useState<FieldProblem[]>([]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setProblems([]);
    try {
      const added = await createOrganization(
        { code: code.trim(), name: name.trim() },
        user?.access_token as string,
      );
      setCode('');
      setName('');
      onAdded(added);
    } catch (error) {
      const found = issuesOf(error).flatMap((issue): FieldProblem[] => {
        const field = issue.loc[1];
        if (field !== 'code' && field !== 'name') return [];
        const text =
          issue.type === 'code_taken' ? t('orgs.errors.codeTaken') : t(`orgs.errors.${field}`);
        return [{ id: `org-${field}`, text }];
      });
      const shown = found.length ? found : [{ id: null, text: t('orgs.errors.failed') }];
      setProblems(shown);
      focus(shown[0]?.id ?? 'org-add-problem');
    }
    setBusy(false);
  }

  const general = problems.find((p) => p.id === null);
  return (
    <form onSubmit={(e) => void submit(e)} noValidate className="mt-8">
      <h2 className="mb-2 text-xl font-semibold">{t('orgs.add.title')}</h2>
      {general && (
        <p
          id="org-add-problem"
          role="alert"
          tabIndex={-1}
          className="mb-4 font-semibold text-red-800"
        >
          {general.text}
        </p>
      )}
      <FieldErrors.Provider value={problems}>
        <TextField
          id="org-code"
          label={t('orgs.add.code')}
          hint={t('orgs.add.codeHint')}
          value={code}
          onChange={setCode}
          maxLength={63}
        />
        <TextField
          id="org-name"
          label={t('orgs.add.name')}
          value={name}
          onChange={setName}
          maxLength={200}
        />
      </FieldErrors.Provider>
      <Button primary type="submit" busy={busy}>
        {t('orgs.add.submit')}
      </Button>
    </form>
  );
}

export function OrganizationsPage() {
  const { t } = useTranslation();
  return <Admin title={t('orgs.title')}>{() => <Organizations />}</Admin>;
}

function Organizations() {
  const { t } = useTranslation();
  const query = usePrivateQuery(['organizations'], listOrganizations);
  const outcome = useOutcome();
  return (
    <>
      <p className="mb-4">{t('orgs.intro')}</p>
      <Outcome outcome={outcome} />
      <Loaded
        query={query}
        loading={t('orgs.loading')}
        problem={(status) => t(status === 403 ? 'orgs.noPermission' : 'orgs.error')}
      >
        {({ organizations }) =>
          organizations.length === 0 ? (
            <p>{t('orgs.none')}</p>
          ) : (
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="border-b border-slate-400">
                  {(['name', 'code', 'status', 'members'] as const).map((h) => (
                    <th key={h} scope="col" className="py-2 pr-4">
                      {t(`orgs.headings.${h}`)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {organizations.map((org) => (
                  <tr key={org.id} className="border-b border-slate-200">
                    <th scope="row" className="py-2 pr-4 text-left font-normal">
                      <Link to={`${LIST}/${org.id}`} className="underline">
                        {org.name}
                      </Link>
                    </th>
                    <td className="py-2 pr-4 font-mono">{org.code}</td>
                    <td className="py-2 pr-4">
                      <Status org={org} />
                    </td>
                    <td className="py-2 pr-4">{org.members}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )
        }
      </Loaded>
      <AddOrganization
        onAdded={(org) => {
          outcome.said(t('orgs.add.done', { name: org.name }));
          void query.refetch();
        }}
      />
    </>
  );
}

// -- one organization --------------------------------------------------------------------

export function OrganizationPage() {
  const { t } = useTranslation();
  return <Admin title={t('orgs.one.title')}>{() => <Organization />}</Admin>;
}

/** Read inside the guard, so nothing is asked of the API before the permission is known. */
function Organization() {
  const { t } = useTranslation();
  const { id = '' } = useParams();
  const orgs = usePrivateQuery(['organizations'], listOrganizations);
  return (
    <>
      <p className="mb-4">
        <Link to={LIST} className="underline">
          {t('orgs.one.back')}
        </Link>
      </p>
      <Loaded
        query={orgs}
        loading={t('orgs.loading')}
        problem={(status) => t(status === 403 ? 'orgs.noPermission' : 'orgs.error')}
      >
        {({ organizations }) => {
          const org = organizations.find((o) => o.id === id);
          return org ? (
            <>
              <h2 className="mb-2 text-xl font-semibold">{org.name}</h2>
              <OneOrganization key={org.id} org={org} onChanged={() => void orgs.refetch()} />
            </>
          ) : (
            <p role="alert">{t('orgs.one.notFound')}</p>
          );
        }}
      </Loaded>
    </>
  );
}

/** Someone's sign-in name, or a neutral word when the identity provider gave none. */
function useNameOf() {
  const { t } = useTranslation();
  return (username: string | null) => username ?? t('orgs.members.noName');
}

function OneOrganization({ org, onChanged }: { org: Organization; onChanged: () => void }) {
  const { t } = useTranslation();
  const { user } = useAuth();
  const token = user?.access_token as string;
  const outcome = useOutcome();
  const members = usePrivateQuery(['organization-members', org.id], (tok) =>
    listMembers(org.id, tok),
  );
  const [name, setName] = useState(org.name);
  const nameOf = useNameOf();
  // 'deactivate', or the id of a membership waiting for a yes to end it.
  const [asking, setAsking] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const changed = () => {
    onChanged();
    void members.refetch();
  };
  const failed = (error: unknown) => {
    const type = issuesOf(error)[0]?.type;
    const status = statusOf(error);
    outcome.refused(
      t(
        type === 'deactivated' || type === 'ended'
          ? `orgs.errors.${type}`
          : status === 404
            ? 'orgs.one.notFound'
            : status === 403
              ? 'orgs.noPermission'
              : 'orgs.errors.failed',
      ),
    );
  };

  async function act(action: () => Promise<unknown>, done: string) {
    setBusy(true);
    try {
      await action();
      outcome.said(done);
      changed();
    } catch (error) {
      failed(error);
    }
    setAsking(null);
    setBusy(false);
  }

  return (
    <>
      <dl className="mb-4 grid grid-cols-[auto_1fr] gap-x-4">
        <dt className="font-semibold">{t('orgs.headings.code')}</dt>
        <dd className="font-mono">{org.code}</dd>
        <dt className="font-semibold">{t('orgs.headings.status')}</dt>
        <dd>
          <Status org={org} />
        </dd>
      </dl>
      <Outcome outcome={outcome} />

      {org.active && (
        <>
          <form
            className="mb-6"
            noValidate
            onSubmit={(e) => {
              e.preventDefault();
              const wanted = name.trim();
              if (!wanted) return outcome.refused(t('orgs.errors.name'));
              void act(
                () => renameOrganization(org.id, wanted, token),
                t('orgs.one.renamed', { name: wanted }),
              );
            }}
          >
            <h2 className="mb-2 text-xl font-semibold">{t('orgs.one.rename')}</h2>
            <TextField
              id="org-rename"
              label={t('orgs.add.name')}
              value={name}
              onChange={setName}
              maxLength={200}
            />
            <Button type="submit" busy={busy}>
              {t('orgs.one.save')}
            </Button>
          </form>

          <section className="mb-6" aria-labelledby="org-deactivate">
            <h2 id="org-deactivate" className="mb-2 text-xl font-semibold">
              {t('orgs.one.deactivate')}
            </h2>
            {asking === 'deactivate' ? (
              <div role="group" aria-label={t('orgs.one.deactivate')}>
                <p className="mb-2">{t('orgs.one.deactivateAsk', { name: org.name })}</p>
                <div className="flex flex-wrap gap-2">
                  <Button
                    primary
                    busy={busy}
                    onClick={() =>
                      void act(
                        () => deactivateOrganization(org.id, token),
                        t('orgs.one.deactivated', { name: org.name }),
                      )
                    }
                  >
                    {t('orgs.one.deactivateYes')}
                  </Button>
                  <Button busy={busy} onClick={() => setAsking(null)}>
                    {t('orgs.one.deactivateNo')}
                  </Button>
                </div>
              </div>
            ) : (
              <>
                <p className="mb-2">{t('orgs.one.deactivateHint')}</p>
                <Button onClick={() => setAsking('deactivate')}>{t('orgs.one.deactivate')}</Button>
              </>
            )}
          </section>
        </>
      )}

      <Loaded
        query={members}
        loading={t('orgs.members.loading')}
        problem={() => t('orgs.members.error')}
      >
        {({ members: all }) => (
          <Members
            current={all.filter((m) => m.ended_at === null)}
            past={all.filter((m) => m.ended_at !== null)}
            asking={asking}
            busy={busy}
            onAsk={setAsking}
            onEnd={(m) =>
              void act(
                () => endMembership(org.id, m.id, token),
                t('orgs.members.ended', { name: nameOf(m.username) }),
              )
            }
          />
        )}
      </Loaded>

      {org.active && (
        <AddPerson
          org={org}
          onAdded={(who) => {
            outcome.said(t('orgs.find.added', { name: nameOf(who.username) }));
            changed();
          }}
          onRefused={outcome.refused}
          clear={outcome.clear}
        />
      )}
    </>
  );
}

function Members({
  current,
  past,
  asking,
  busy,
  onAsk,
  onEnd,
}: {
  current: Member[];
  past: Member[];
  asking: string | null;
  busy: boolean;
  onAsk: (id: string | null) => void;
  onEnd: (member: Member) => void;
}) {
  const { t, i18n } = useTranslation();
  const nameOf = useNameOf();
  const when = (iso: string) => moment(iso, i18n.language);
  const who = (m: Member) => (
    <>
      {nameOf(m.username)}
      {m.username === null && <span className="ml-2 font-mono text-xs">{m.subject}</span>}
    </>
  );
  return (
    <>
      <h2 className="mb-2 text-xl font-semibold">{t('orgs.members.title')}</h2>
      {current.length === 0 ? (
        <p className="mb-6">{t('orgs.members.none')}</p>
      ) : (
        <table className="mb-6 w-full border-collapse text-left">
          <thead>
            <tr className="border-b border-slate-400">
              <th scope="col" className="py-2 pr-4">
                {t('orgs.members.person')}
              </th>
              <th scope="col" className="py-2 pr-4">
                {t('orgs.members.since')}
              </th>
              <th scope="col" className="py-2">
                {t('orgs.members.actions')}
              </th>
            </tr>
          </thead>
          <tbody>
            {current.map((m) => (
              <tr key={m.id} className="border-b border-slate-200 align-top">
                <th scope="row" className="py-2 pr-4 text-left font-normal">
                  {who(m)}
                </th>
                <td className="py-2 pr-4">{when(m.started_at)}</td>
                <td className="py-2">
                  {asking === m.id ? (
                    <div role="group" aria-label={nameOf(m.username)}>
                      <p className="mb-2">
                        {t('orgs.members.endAsk', { name: nameOf(m.username) })}
                      </p>
                      <div className="flex flex-wrap gap-2">
                        <Button primary busy={busy} onClick={() => onEnd(m)}>
                          {t('orgs.members.endYes')}
                        </Button>
                        <Button busy={busy} onClick={() => onAsk(null)}>
                          {t('orgs.members.endNo')}
                        </Button>
                      </div>
                    </div>
                  ) : (
                    <Button onClick={() => onAsk(m.id)}>
                      {t('orgs.members.end')}
                      <span className="sr-only">: {nameOf(m.username)}</span>
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {past.length > 0 && (
        <>
          <h3 className="mb-2 text-lg font-semibold">{t('orgs.members.past')}</h3>
          <table className="mb-6 w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-slate-400">
                <th scope="col" className="py-2 pr-4">
                  {t('orgs.members.person')}
                </th>
                <th scope="col" className="py-2 pr-4">
                  {t('orgs.members.since')}
                </th>
                <th scope="col" className="py-2">
                  {t('orgs.members.until')}
                </th>
              </tr>
            </thead>
            <tbody>
              {past.map((m) => (
                <tr key={m.id} className="border-b border-slate-200">
                  <th scope="row" className="py-2 pr-4 text-left font-normal">
                    {who(m)}
                  </th>
                  <td className="py-2 pr-4">{when(m.started_at)}</td>
                  <td className="py-2">{when(m.ended_at as string)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </>
  );
}

function AddPerson({
  org,
  onAdded,
  onRefused,
  clear,
}: {
  org: Organization;
  onAdded: (who: KnownUser) => void;
  onRefused: (text: ReactNode) => void;
  clear: () => void;
}) {
  const { t } = useTranslation();
  const nameOf = useNameOf();
  const { user } = useAuth();
  const token = user?.access_token as string;
  const [q, setQ] = useState('');
  const [found, setFound] = useState<KnownUser[] | null>(null);
  const [busy, setBusy] = useState(false);

  async function search(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    clear();
    try {
      setFound((await findUsers(q.trim(), token)).users);
    } catch {
      setFound(null);
      onRefused(t('orgs.find.error'));
    }
    setBusy(false);
  }

  async function add(who: KnownUser) {
    setBusy(true);
    try {
      await addMember(org.id, who.subject, token);
      setFound(null);
      setQ('');
      onAdded(who);
    } catch (error) {
      const issue = issuesOf(error)[0];
      const name = nameOf(who.username);
      if (
        issue?.type === 'already_member' &&
        issue.organization &&
        issue.organization.id !== org.id
      )
        onRefused(
          <>
            {t('orgs.find.elsewhere', { name, org: issue.organization.name })}{' '}
            <Link to={`${LIST}/${issue.organization.id}`} className="underline">
              {t('orgs.find.goThere', { org: issue.organization.name })}
            </Link>
          </>,
        );
      else if (issue?.type === 'already_member') onRefused(t('orgs.find.already', { name }));
      else if (issue?.type === 'unknown_user') onRefused(t('orgs.find.unknown'));
      else if (issue?.type === 'deactivated') onRefused(t('orgs.errors.deactivated'));
      else onRefused(t('orgs.errors.failed'));
    }
    setBusy(false);
  }

  return (
    <section aria-labelledby="org-add-person">
      <h2 id="org-add-person" className="mb-2 text-xl font-semibold">
        {t('orgs.find.title')}
      </h2>
      <form onSubmit={(e) => void search(e)} noValidate>
        <TextField
          id="org-find"
          label={t('orgs.find.label')}
          hint={t('orgs.find.hint')}
          value={q}
          onChange={setQ}
          required={false}
          maxLength={200}
        />
        <Button type="submit" busy={busy}>
          {t('orgs.find.search')}
        </Button>
      </form>
      {found !== null &&
        (found.length === 0 ? (
          <p role="status" className="mt-4">
            {t('orgs.find.none')}
          </p>
        ) : (
          <ul className="mt-4" aria-label={t('orgs.find.results')}>
            {found.map((who) => (
              <li
                key={who.subject}
                className="flex flex-wrap items-center gap-4 border-b border-slate-200 py-2"
              >
                <span>
                  {nameOf(who.username)}
                  {who.username === null && (
                    <span className="ml-2 font-mono text-xs">{who.subject}</span>
                  )}
                </span>
                <span className="text-sm text-slate-700">
                  {who.organization
                    ? t('orgs.find.in', { org: who.organization.name })
                    : t('orgs.find.inNone')}
                </span>
                <Button busy={busy} onClick={() => void add(who)}>
                  {t('orgs.find.add')}
                  <span className="sr-only">: {nameOf(who.username)}</span>
                </Button>
              </li>
            ))}
          </ul>
        ))}
    </section>
  );
}
