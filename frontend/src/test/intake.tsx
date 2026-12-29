/** Helpers for tests of the SNAP pages: a fake API, the app, and a synthetic household. */
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';

import { AppRoutes } from '../App';
import { emptyDraft, type Draft } from '../intake/draft';
import { FACT_CODES } from '../lib/personFacts';
import type { SnapIntakeAges } from '../lib/snapApplications';
import { fakeManager, fakeUser, type FakeManager } from './fakeAuth';
import { renderWithProviders } from './render';

export const NOBODY_SIGNED = { online: null, forms: [], representatives: [] };
export const APPLICATION_ID = '00000000-0000-4000-8000-000000000115';
const CREATED = {
  application_id: APPLICATION_ID,
  people: [{ ref: 'p1', person_id: '00000000-0000-4000-8000-000000000001' }],
};

const reply = (status: number, body: unknown) =>
  Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) });

/** Whom the form asks what, as the API says it. */
export const AGES: SnapIntakeAges = {
  student: { start: 18, under: 50 },
  time_limit: { start: 18, under: 65 },
  no_time_limit_with_child_under: 14,
  child_care: { start: 6, under: 12 },
  student_earnings_under: 18,
  elderly_from: 60,
};

export const WORKER = [
  'person:read',
  'person:write',
  'determination:create',
  'determination:read',
  'notice:record',
];
export const ASSISTER = ['person:read', 'person:write'];

/** All that a page asks before anyone signs in: whether the API runs, and if in DEMO MODE. */
export const BEFORE_SIGN_IN = ['/api/healthz'];

/** Stubs the API: `post` decides what each submission gets, and `get` what each path holds. */
export function stubApi({
  demo = false,
  permissions = ['profile:read', 'person:read', 'person:write'],
  roles = [],
  meStatus = 200,
  post = () => reply(201, CREATED),
  put = () => reply(500, {}),
  get = {},
  ages = () => reply(200, { ages: AGES }),
}: {
  demo?: boolean;
  permissions?: string[];
  roles?: string[];
  meStatus?: number;
  post?: (url: string) => Promise<unknown>;
  /** Saves to finish later (#42). */
  put?: (url: string) => Promise<unknown>;
  get?: Record<string, () => Promise<unknown>>;
  ages?: () => Promise<unknown>;
} = {}) {
  const fetchMock = vi.fn((url: string, init?: RequestInit) => {
    if (init?.method === 'POST') return post(url);
    if (init?.method === 'PUT') return put(url);
    if (url.endsWith('/v1/me')) {
      const me = { subject: 'user-0001', username: 'worker1', roles, purposes: [] };
      return reply(meStatus, { ...me, permissions });
    }
    if (url === '/api/healthz') return reply(200, { status: 'ok', demo_mode: demo });
    if (url.startsWith('/api/v2/snap/intake-ages?on=')) return ages();
    const found = get[url.replace('/api', '')];
    if (found) return found();
    // Every page that decides an application asks who signed it: nobody on record, by default.
    if (url.startsWith('/api/v1/signed-forms/')) return reply(200, NOBODY_SIGNED);
    return reply(404, {});
  });
  vi.stubGlobal('fetch', fetchMock);
  /** Every path asked, in order. */
  const asked = () => fetchMock.mock.calls.map(([url]) => url);
  const posts = () =>
    fetchMock.mock.calls
      .filter(([, init]) => init?.method === 'POST')
      .map(([url, init]) => ({
        url,
        headers: init?.headers as Record<string, string>,
        body: JSON.parse(init?.body as string) as Record<string, unknown>,
      }));
  const puts = () =>
    fetchMock.mock.calls
      .filter(([, init]) => init?.method === 'PUT')
      .map(([url, init]) => ({
        url,
        body: JSON.parse(init?.body as string) as Record<string, unknown>,
      }));
  /** The paths read, without `/v1/me`, `/healthz` and the ages, which hold nothing about a
   * household. */
  const reads = () =>
    fetchMock.mock.calls
      .filter(
        ([url, init]) =>
          !['POST', 'PUT'].includes(init?.method ?? 'GET') &&
          !/\/(me|healthz|intake-ages\?on=.*)$/.test(url),
      )
      .map(([url]) => url);
  return { fetchMock, asked, posts, puts, reads };
}
export const respond = reply;

export function renderApp(path: string, manager = fakeManager({ user: fakeUser() })) {
  return { manager, ...renderWithProviders(<AppRoutes />, { manager, path }) };
}
export const renderForm = (manager?: FakeManager) => renderApp('/snap/apply', manager);

export const button = (name: string | RegExp) => screen.getByRole('button', { name });
export const click = (name: string | RegExp) => userEvent.click(button(name));
export const group = (name: string) => within(screen.getByRole('group', { name }));

export async function fillPerson(
  n: number,
  person: { given: string; born: string; family?: string; status?: string; disabled?: boolean },
) {
  const g = group(`Person ${n}`);
  await userEvent.type(g.getByLabelText('First name'), person.given);
  await userEvent.type(g.getByLabelText('Last name'), person.family ?? 'Prueba');
  await userEvent.type(g.getByLabelText('Date of birth'), person.born);
  await userEvent.selectOptions(
    g.getByLabelText('Citizenship or immigration status'),
    person.status ?? 'us_citizen',
  );
  await userEvent.click(g.getByRole('radio', { name: person.disabled ? 'Yes' : 'No' }));
}

/** "I don't know" to every question in view that offers it: a voluntary choice, such as sex at
 * birth (#51), is left empty instead. */
export async function nobodyKnows() {
  for (const radio of screen.queryAllByRole('radio', { name: "I don't know" })) {
    await userEvent.click(radio);
  }
  for (const select of within(screen.getByRole('main')).queryAllByRole('combobox')) {
    if (within(select).queryByRole('option', { name: "I don't know" }))
      await userEvent.selectOptions(select, "I don't know");
  }
}

/** One complete person about whom nothing more is known: the shortest application. */
export async function fillToReview() {
  await screen.findByRole('heading', { level: 2, name: 'Step 1 of 9: People' });
  await fillPerson(1, { given: 'Ana', born: '1990-01-02' });
  for (let i = 0; i < 6; i += 1) await click('Next');
  await nobodyKnows();
  await click('Next');
  await nobodyKnows();
  await click('Next');
  await screen.findByRole('heading', { level: 2, name: 'Step 9 of 9: Review and submit' });
}

/** A valid synthetic two-person draft, for tests of the draft's own functions. */
export function twoPeople(): Draft {
  const person = {
    family_name: 'Prueba',
    citizenship_status: 'us_citizen',
    disabled: 'no',
  } as const;
  return {
    ...emptyDraft(),
    nextPerson: 3,
    people: [
      { id: 'p1', given_name: 'Ana', birth_date: '1990-01-02', ...person },
      { id: 'p2', given_name: 'Luis', birth_date: '2015-03-04', ...person },
    ],
    living_together: { everyone: 'yes', groups: {} },
    purchase_and_prepare_together: { everyone: 'yes', groups: {} },
    household: {
      living_arrangement: 'unknown',
      ri_works: 'unknown',
      farmworker: 'unknown',
    },
    about: {
      p1: { ssn_status: 'unknown', enrollment: 'unknown' },
      p2: { ssn_status: 'unknown' },
    },
  };
}

/** Empty answers for what a person's page lists for the T-MSIS file (#50) and the 834 (#51):
 * their addresses and each kind of fact. */
export function noTmsisRecords(personId: string): Record<string, () => Promise<unknown>> {
  const at = `/v1/people/${personId}`;
  return {
    [`${at}/residences`]: () => reply(200, { residences: [] }),
    ...Object.fromEntries(
      FACT_CODES.map((code) => [`${at}/facts/${code}`, () => reply(200, { facts: [] })]),
    ),
  };
}
