import { cleanup, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { KnownUser, Member, Organization } from '../lib/organizations';
import { renderApp } from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';

const ADMIN = ['profile:read', 'account:manage'];
const A = '00000000-0000-4000-8000-0000000000a1';
const B = '00000000-0000-4000-8000-0000000000b1';
const NORTH: Organization = {
  id: A,
  code: 'navigators-north',
  name: 'Navigators North',
  active: true,
  deactivated_at: null,
  members: 1,
};
const SOUTH: Organization = {
  id: B,
  code: 'navigators-south',
  name: 'Navigators South',
  active: false,
  deactivated_at: '2026-12-01T15:00:00Z',
  members: 0,
};
const MEMBER: Member = {
  id: '00000000-0000-4000-8000-0000000000c1',
  subject: 'sub-assister1',
  username: 'assister1',
  started_at: '2026-12-02T15:00:00Z',
  ended_at: null,
};
const FORMER: Member = {
  ...MEMBER,
  id: '00000000-0000-4000-8000-0000000000c2',
  subject: 'sub-gone',
  username: null,
  ended_at: '2026-12-10T15:00:00Z',
};

type Reply = { status: number; body: unknown };
type Route = (body: Record<string, unknown> | null) => Reply;
const ok = (body: unknown, status = 200): Reply => ({ status, body });

/** A fake API: `routes` by "METHOD /path" (without /api); /v1/me says what the user may do. */
function api(routes: Record<string, Route | Reply[]>, permissions = ADMIN) {
  const calls: { method: string; url: string; body: Record<string, unknown> | null }[] = [];
  const fetchMock = vi.fn((url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET';
    const path = url.replace(/^\/api/, '');
    const body = init?.body ? (JSON.parse(init.body as string) as Record<string, unknown>) : null;
    calls.push({ method, url: path, body });
    let reply: Reply = { status: 404, body: {} };
    if (path === '/v1/me')
      reply = ok({ subject: 'admin', username: 'admin1', roles: [], purposes: [], permissions });
    else if (path === '/healthz') reply = ok({ status: 'ok', demo_mode: false });
    else {
      const route = routes[`${method} ${path}`];
      if (Array.isArray(route)) reply = (route.length > 1 ? route.shift() : route[0]) as Reply;
      else if (route) reply = route(body);
    }
    return Promise.resolve({
      ok: reply.status < 400,
      status: reply.status,
      json: () => Promise.resolve(reply.body),
    });
  });
  vi.stubGlobal('fetch', fetchMock);
  return { calls, sent: (method: string) => calls.filter((c) => c.method === method) };
}

const orgs = (...organizations: Organization[]) => ok({ organizations });
const members = (...found: Member[]) => ok({ members: found });
const users = (...found: KnownUser[]) => ok({ users: found });
const click = (name: string | RegExp) => userEvent.click(screen.getByRole('button', { name }));

silentConsole();
afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

describe('the list of organizations', () => {
  it('lists them and adds one', async () => {
    const added: Organization = {
      ...NORTH,
      id: 'new',
      code: 'navigators-east',
      name: 'East',
      members: 0,
    };
    const { sent } = api({
      'GET /v1/organizations': [orgs(NORTH, SOUTH), orgs(NORTH, SOUTH, added)],
      'POST /v1/organizations': () => ok(added, 201),
    });
    const { container } = renderApp('/admin/organizations');
    const table = await screen.findByRole('table');
    const rows = within(table).getAllByRole('row').slice(1);
    expect(rows.map((r) => r.textContent)).toEqual([
      'Navigators Northnavigators-northActive1',
      expect.stringMatching(/^Navigators Southnavigators-southDeactivated .*0$/),
    ]);
    expect(within(table).getByRole('link', { name: 'Navigators North' })).toHaveAttribute(
      'href',
      `/admin/organizations/${A}`,
    );
    expect(await axeViolations(container)).toEqual([]);

    await userEvent.type(screen.getByLabelText('Code'), ' navigators-east ');
    await userEvent.type(screen.getByLabelText('Name'), 'East');
    await click('Add organization');
    expect(await screen.findByText('Added East.')).toHaveAttribute('role', 'status');
    expect(sent('POST')).toEqual([
      { method: 'POST', url: '/v1/organizations', body: { code: 'navigators-east', name: 'East' } },
    ]);
    expect(await screen.findByRole('link', { name: 'East' })).toBeInTheDocument();
    expect(screen.getByLabelText('Code')).toHaveValue('');
  });

  it('says why a code or name is refused, at the field', async () => {
    api({
      'GET /v1/organizations': [orgs()],
      'POST /v1/organizations': [
        ok({ detail: [{ type: 'code_taken', loc: ['body', 'code'], msg: 'taken' }] }, 409),
        ok({ detail: [{ type: 'string_too_short', loc: ['body', 'name'], msg: 'short' }] }, 422),
        ok({}, 500),
      ],
    });
    renderApp('/admin/organizations');
    expect(await screen.findByText('There are no organizations yet.')).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('Code'), 'navigators-north');
    await click('Add organization');
    const code = screen.getByLabelText('Code');
    await waitFor(() => expect(code).toHaveFocus());
    expect(code).toHaveAccessibleDescription(/Another organization already has this code/);
    expect(code).toHaveAttribute('aria-invalid', 'true');

    await click('Add organization');
    const name = screen.getByLabelText('Name');
    await waitFor(() => expect(name).toHaveFocus());
    expect(name).toHaveAccessibleDescription('Enter a name of 200 characters or fewer.');

    await click('Add organization');
    expect(await screen.findByRole('alert')).toHaveTextContent(/didn't work. Nothing was changed/);
  });

  it("tells someone who isn't an account administrator", async () => {
    api({}, ['profile:read', 'person:read', 'person:write']);
    renderApp('/admin/organizations');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "You don't have access to manage organizations. Only account administrators can.",
    );
  });

  it('says so when the API refuses, and is linked from the menu', async () => {
    api({ 'GET /v1/organizations': [ok({}, 403)] });
    renderApp('/');
    await userEvent.click(
      within(screen.getByRole('navigation')).getByRole('link', { name: 'Organizations' }),
    );
    expect(await screen.findByRole('alert')).toHaveTextContent(/don't have access/);
    cleanup();
    api({ 'GET /v1/organizations': [ok({}, 500)] });
    renderApp('/admin/organizations');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The organizations could not be loaded.',
    );
  });
});

describe('one organization', () => {
  const open = async (routes: Record<string, Route | Reply[]>) => {
    const fake = api({
      'GET /v1/organizations': [orgs(NORTH, SOUTH)],
      [`GET /v1/organizations/${A}/members`]: [members(MEMBER, FORMER)],
      ...routes,
    });
    const rendered = renderApp(`/admin/organizations/${A}`);
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Organization');
    await screen.findByRole('heading', { level: 2, name: 'Navigators North' });
    await screen.findByRole('heading', { name: 'People in this organization' });
    return { ...fake, ...rendered };
  };

  it('shows who is in it now and who was', async () => {
    const { container } = await open({});
    const [now, past] = screen.getAllByRole('table');
    expect(within(now as HTMLElement).getAllByRole('row')[1]).toHaveTextContent(
      /^assister1.*End membership/,
    );
    const formerRow = within(past as HTMLElement).getAllByRole('row')[1] as HTMLElement;
    expect(formerRow).toHaveTextContent(/^Name not givensub-gone/);
    expect(screen.getByRole('heading', { name: 'Past members' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'All organizations' })).toHaveAttribute(
      'href',
      '/admin/organizations',
    );
    expect(await axeViolations(container)).toEqual([]);
  });

  it('renames it', async () => {
    const { sent } = await open({
      [`PATCH /v1/organizations/${A}`]: [
        ok({ ...NORTH, name: 'North Navigators' }),
        ok({ detail: [{ type: 'deactivated', loc: [], msg: 'x' }] }, 409),
      ],
    });
    const name = screen.getByLabelText('Name');
    await userEvent.clear(name);
    await click('Save the name');
    expect(await screen.findByRole('alert')).toHaveTextContent('Enter a name of 200 characters');
    expect(sent('PATCH')).toEqual([]);
    await userEvent.type(name, 'North Navigators');
    await click('Save the name');
    const done = await screen.findByText('Renamed to North Navigators.');
    await waitFor(() => expect(done).toHaveFocus());
    expect(sent('PATCH')).toEqual([
      { method: 'PATCH', url: `/v1/organizations/${A}`, body: { name: 'North Navigators' } },
    ]);
    await click('Save the name');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "This organization is deactivated, so it can't be changed.",
    );
  });

  it('deactivates it after asking', async () => {
    const { sent } = await open({
      [`POST /v1/organizations/${A}/deactivate`]: () => ok({ ...NORTH, active: false }),
    });
    await click('Deactivate');
    const ask = screen.getByRole('group', { name: 'Deactivate' });
    expect(ask).toHaveTextContent('Deactivate Navigators North? Every membership ends now');
    await userEvent.click(within(ask).getByRole('button', { name: 'No, keep it' }));
    expect(sent('POST')).toEqual([]);
    await click('Deactivate');
    await click('Yes, deactivate');
    expect(
      await screen.findByText('Navigators North is deactivated. Every membership in it has ended.'),
    ).toBeInTheDocument();
    expect(sent('POST')).toEqual([
      { method: 'POST', url: `/v1/organizations/${A}/deactivate`, body: {} },
    ]);
  });

  it('ends a membership after asking', async () => {
    const { sent } = await open({
      [`POST /v1/organizations/${A}/members/${MEMBER.id}/end`]: [
        ok({ ...MEMBER, ended_at: '2026-12-22T15:00:00Z' }),
        ok({ detail: [{ type: 'ended', loc: [], msg: 'x' }] }, 409),
        ok({}, 404),
      ],
    });
    await click('End membership: assister1');
    const ask = screen.getByRole('group', { name: 'assister1' });
    expect(ask).toHaveTextContent("End assister1's membership?");
    await userEvent.click(within(ask).getByRole('button', { name: 'No, keep it' }));
    await click('End membership: assister1');
    await click('Yes, end it');
    expect(await screen.findByText("assister1's membership has ended.")).toBeInTheDocument();
    expect(sent('POST')).toEqual([
      { method: 'POST', url: `/v1/organizations/${A}/members/${MEMBER.id}/end`, body: {} },
    ]);
    await click('End membership: assister1');
    await click('Yes, end it');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'That membership has already ended.',
    );
    await click('End membership: assister1');
    await click('Yes, end it');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'There is no organization at this address.',
    );
  });

  it('adds someone who has signed in, or says where they belong', async () => {
    const nora: KnownUser = { subject: 'sub-nora', username: 'nora', organization: null };
    const sam: KnownUser = {
      subject: 'sub-sam',
      username: 'sam',
      organization: { id: B, name: 'Navigators South' },
    };
    const nameless: KnownUser = { subject: 'sub-x', username: null, organization: null };
    const { sent } = await open({
      'GET /v1/users?q=n': [users(nora, sam, nameless)],
      'GET /v1/users?q=': [users(), ok({}, 500)],
      [`POST /v1/organizations/${A}/members`]: (body) =>
        body?.subject === 'sub-nora'
          ? ok({ ...MEMBER, subject: 'sub-nora', username: 'nora' }, 201)
          : body?.subject === 'sub-sam'
            ? ok(
                {
                  detail: [
                    {
                      type: 'already_member',
                      loc: ['body', 'subject'],
                      msg: 'x',
                      organization: { id: B, name: 'Navigators South' },
                    },
                  ],
                },
                409,
              )
            : ok({ detail: [{ type: 'unknown_user', loc: ['body', 'subject'], msg: 'x' }] }, 422),
    });
    await click('Search');
    expect(await screen.findByText('Nobody who has signed in matches.')).toBeInTheDocument();
    await click('Search');
    expect(await screen.findByRole('alert')).toHaveTextContent("The search didn't work.");

    await userEvent.type(screen.getByLabelText('Sign-in name'), 'n');
    await click('Search');
    const found = await screen.findByRole('list', { name: 'People found' });
    expect(
      within(found)
        .getAllByRole('listitem')
        .map((li) => li.textContent),
    ).toEqual([
      'noraIn no organizationAdd: nora',
      'samIn Navigators SouthAdd: sam',
      'Name not givensub-xIn no organizationAdd: Name not given',
    ]);

    await click('Add: sam');
    const refused = await screen.findByRole('alert');
    expect(refused).toHaveTextContent(
      'sam already belongs to Navigators South. End that membership first, then add them here.',
    );
    expect(within(refused).getByRole('link', { name: 'Go to Navigators South' })).toHaveAttribute(
      'href',
      `/admin/organizations/${B}`,
    );
    await click('Add: Name not given');
    expect(await screen.findByRole('alert')).toHaveTextContent("hasn't signed in yet");

    await click('Add: nora');
    expect(await screen.findByText('Added nora.')).toBeInTheDocument();
    expect(sent('POST').map((c) => c.body)).toEqual([
      { subject: 'sub-sam' },
      { subject: 'sub-x' },
      { subject: 'sub-nora' },
    ]);
    expect(screen.queryByRole('list', { name: 'People found' })).toBeNull();
  });

  it('refuses someone already in it, and a change to a deactivated one', async () => {
    const nora: KnownUser = {
      subject: 'sub-nora',
      username: 'nora',
      organization: { id: A, name: 'Navigators North' },
    };
    await open({
      'GET /v1/users?q=': [users(nora)],
      [`POST /v1/organizations/${A}/members`]: [
        ok(
          {
            detail: [
              {
                type: 'already_member',
                loc: ['body', 'subject'],
                msg: 'x',
                organization: { id: A, name: 'Navigators North' },
              },
            ],
          },
          409,
        ),
        ok({ detail: [{ type: 'deactivated', loc: [], msg: 'x' }] }, 409),
        ok({}, 500),
      ],
    });
    await click('Search');
    await screen.findByRole('button', { name: 'Add: nora' });
    await click('Add: nora');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'nora is already in this organization.',
    );
    await click('Add: nora');
    expect(await screen.findByRole('alert')).toHaveTextContent('This organization is deactivated');
    await click('Add: nora');
    expect(await screen.findByRole('alert')).toHaveTextContent("That didn't work.");
  });

  it('says so when the API refuses the organizations or a change', async () => {
    api({ 'GET /v1/organizations': [ok({}, 403)] });
    renderApp(`/admin/organizations/${A}`);
    expect(await screen.findByRole('alert')).toHaveTextContent(/don't have access/);
    cleanup();
    api({ 'GET /v1/organizations': [ok({}, 500)] });
    renderApp(`/admin/organizations/${A}`);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The organizations could not be loaded.',
    );
    cleanup();
    await open({ [`PATCH /v1/organizations/${A}`]: [ok({}, 403), ok({}, 500)] });
    await click('Save the name');
    expect(await screen.findByRole('alert')).toHaveTextContent(/don't have access/);
    await click('Save the name');
    expect(await screen.findByRole('alert')).toHaveTextContent("That didn't work.");
  });

  it('shows a deactivated one without anything to change, and an unknown one', async () => {
    api({
      'GET /v1/organizations': [orgs(NORTH, SOUTH)],
      [`GET /v1/organizations/${B}/members`]: [members(), ok({}, 500)],
    });
    renderApp(`/admin/organizations/${B}`);
    expect(await screen.findByText('Nobody is in this organization now.')).toBeInTheDocument();
    expect(screen.getByText(/^Deactivated /)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Deactivate' })).toBeNull();
    expect(screen.queryByLabelText('Sign-in name')).toBeNull();
    cleanup();
    api({
      'GET /v1/organizations': [orgs(NORTH)],
      [`GET /v1/organizations/${A}/members`]: [ok({}, 500)],
    });
    renderApp(`/admin/organizations/${A}`);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The people in this organization could not be loaded.',
    );
    cleanup();
    api({ 'GET /v1/organizations': [orgs(NORTH)] });
    renderApp(`/admin/organizations/${B}`);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'There is no organization at this address.',
    );
  });
});
