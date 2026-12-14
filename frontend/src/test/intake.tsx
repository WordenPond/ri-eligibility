/** Helpers for tests of the SNAP pages: a fake API, the app, and a synthetic household. */
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';

import { AppRoutes } from '../App';
import { emptyDraft, type Draft } from '../intake/draft';
import { fakeManager, fakeUser, type FakeManager } from './fakeAuth';
import { renderWithProviders } from './render';

export const APPLICATION_ID = '00000000-0000-4000-8000-000000000115';
const CREATED = {
  application_id: APPLICATION_ID,
  people: [{ ref: 'p1', person_id: '00000000-0000-4000-8000-000000000001' }],
};

const reply = (status: number, body: unknown) =>
  Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) });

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
  meStatus = 200,
  post = () => reply(201, CREATED),
  get = {},
}: {
  demo?: boolean;
  permissions?: string[];
  meStatus?: number;
  post?: () => Promise<unknown>;
  get?: Record<string, () => Promise<unknown>>;
} = {}) {
  const fetchMock = vi.fn((url: string, init?: RequestInit) => {
    if (init?.method === 'POST') return post();
    if (url.endsWith('/v1/me')) {
      const me = { subject: 'user-0001', username: 'worker1', roles: [], purposes: [] };
      return reply(meStatus, { ...me, permissions });
    }
    if (url === '/api/healthz') return reply(200, { status: 'ok', demo_mode: demo });
    return (get[url.replace('/api', '')] ?? (() => reply(404, {})))();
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
  /** The paths read, without `/v1/me` and `/healthz`, which every page reads. */
  const reads = () =>
    fetchMock.mock.calls
      .filter(([url, init]) => init?.method !== 'POST' && !/\/(me|healthz)$/.test(url))
      .map(([url]) => url);
  return { fetchMock, asked, posts, reads };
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

/** One complete person, and no income, expenses or resources: the shortest application. */
export async function fillToReview() {
  await screen.findByRole('heading', { level: 2, name: 'Step 1 of 7: People' });
  await fillPerson(1, { given: 'Ana', born: '1990-01-02' });
  for (let i = 0; i < 6; i += 1) await click('Next');
  await screen.findByRole('heading', { level: 2, name: 'Step 7 of 7: Review and submit' });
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
  };
}
