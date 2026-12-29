/** The managed care plans a policy administrator sets up for the 834 enrollment files (#51).
 * Synthetic plans only: never a real plan's name or employer identification number. */
import { cleanup, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { Plan } from '../lib/managedCarePlans';
import { click, renderApp, respond, stubApi } from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';

silentConsole();
afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

const ADMIN = ['profile:read', 'policy:manage'];
const PLANS = '/v1/managed-care-plans';
const A: Plan = {
  plan_id: 'SYNPLAN1',
  name: 'Synthetic Health Plan A',
  fein: '00-0000001',
  trading_partner_id: 'SYNTP0001',
};
const B: Plan = {
  plan_id: 'SYNPLAN2',
  name: 'Synthetic Health Plan B',
  fein: '00-0000002',
  trading_partner_id: 'SYNTP0002',
};

/** `lists` answers each read in turn, the last one again and again. */
function show(
  lists: (() => Promise<unknown>)[],
  {
    permissions = ADMIN,
    post = () => respond(201, B),
    put = () => respond(200, A),
  }: {
    permissions?: string[];
    post?: (url: string) => Promise<unknown>;
    put?: (url: string) => Promise<unknown>;
  } = {},
) {
  type Answer = () => Promise<unknown>;
  const read = () => ((lists.length > 1 ? lists.shift() : lists[0]) as Answer)();
  const api = stubApi({ permissions, post, put, get: { [PLANS]: read } });
  return { ...api, ...renderApp('/admin/managed-care-plans') };
}

const list =
  (...plans: Plan[]) =>
  () =>
    respond(200, { plans });
const form = (name: string) => within(screen.getByRole('form', { name }));
const issue = (field: string) => ({
  detail: [{ type: 'string_pattern_mismatch', loc: ['body', field], msg: 'x' }],
});

describe('the managed care plans', () => {
  it('lists them, and a policy administrator adds one', async () => {
    const { posts, container } = show([list(A), list(A, B)]);
    const table = await screen.findByRole('table');
    await screen.findByRole('link', { name: 'Managed care plans' });
    expect(
      within(table)
        .getAllByRole('row')
        .slice(1)
        .map((r) => r.textContent),
    ).toEqual(['SYNPLAN1Synthetic Health Plan A00-0000001SYNTP0001Change SYNPLAN1']);
    expect(
      within(screen.getByRole('navigation')).getByRole('link', { name: 'Managed care plans' }),
    ).toHaveAttribute('href', '/admin/managed-care-plans');
    expect(await axeViolations(container)).toEqual([]);

    const add = form('Add a plan');
    await userEvent.type(add.getByLabelText("The State's plan number"), ' SYNPLAN2 ');
    await userEvent.type(add.getByLabelText('Name'), 'Synthetic Health Plan B');
    await userEvent.type(add.getByLabelText('Employer identification number'), '00-0000002');
    await userEvent.type(add.getByLabelText('Trading partner ID'), 'SYNTP0002');
    await click('Add the plan');
    expect(await screen.findByText('Plan SYNPLAN2 is added.')).toHaveAttribute('role', 'status');
    expect(posts()).toEqual([
      { url: `/api${PLANS}`, headers: expect.anything() as unknown, body: B },
    ]);
    expect(await screen.findByText('Synthetic Health Plan B')).toBeInTheDocument();
    expect(add.getByLabelText("The State's plan number")).toHaveValue('');
  });

  it('says at each field what is wrong before sending anything', async () => {
    const { posts } = show([list()]);
    expect(await screen.findByText('No plans are set up yet.')).toBeInTheDocument();
    const add = form('Add a plan');
    await userEvent.type(add.getByLabelText("The State's plan number"), 'SYN PLAN');
    await userEvent.type(add.getByLabelText('Name'), 'Plan <A>');
    await userEvent.type(add.getByLabelText('Employer identification number'), '000000001');
    await click('Add the plan');
    const number = add.getByLabelText("The State's plan number");
    await waitFor(() => expect(number).toHaveFocus());
    expect(number).toHaveAccessibleDescription(/up to 12 letters and numbers, with no spaces/);
    expect(add.getByLabelText('Name')).toHaveAccessibleDescription(/Give the plan's name/);
    expect(add.getByLabelText('Employer identification number')).toHaveAccessibleDescription(
      /two digits, a dash, then seven digits\.$/,
    );
    expect(add.getByLabelText('Trading partner ID')).toHaveAccessibleDescription(
      /Give the trading partner ID/,
    );
    expect(posts()).toHaveLength(0);
  });

  it('says plainly why the API refused one', async () => {
    const answers = [
      () => respond(409, { detail: { type: 'plan_number_taken', msg: 'taken' } }),
      () => respond(422, issue('fein')),
      () => respond(422, { detail: [{ type: 'x', loc: ['body'], msg: 'x' }] }),
      () => respond(403, {}),
      () => respond(401, {}),
    ];
    show([list(A)], { post: () => (answers.shift() as () => Promise<unknown>)() });
    await screen.findByRole('table');
    const add = form('Add a plan');
    await userEvent.type(await add.findByLabelText("The State's plan number"), 'SYNPLAN1');
    await userEvent.type(add.getByLabelText('Name'), 'Synthetic Health Plan C');
    await userEvent.type(add.getByLabelText('Employer identification number'), '00-0000003');
    await userEvent.type(add.getByLabelText('Trading partner ID'), 'SYNTP0003');
    await click('Add the plan');
    await waitFor(() =>
      expect(add.getByLabelText("The State's plan number")).toHaveAccessibleDescription(
        /Another plan already has this number/,
      ),
    );
    await click('Add the plan');
    await waitFor(() => expect(add.getByLabelText('Employer identification number')).toHaveFocus());
    for (const said of [
      'It could not be saved. Please try again.',
      'Only a policy administrator may set up managed care plans.',
      'Your session has ended. Sign in and try again.',
    ]) {
      await click('Add the plan');
      expect(await add.findByRole('alert')).toHaveTextContent(said);
    }
  });

  it('changes a plan, but never its number', async () => {
    let answer = () => respond(422, issue('trading_partner_id'));
    const changed = { ...A, name: 'Synthetic Health Plan A2' };
    const { puts } = show([list(A, B), list(changed, B)], { put: () => answer() });
    await screen.findByRole('button', { name: 'Change SYNPLAN1' });
    await click('Change SYNPLAN1');
    const change = form('Change plan SYNPLAN1');
    expect(change.queryByLabelText("The State's plan number")).toBeNull();
    expect(change.getByLabelText('Trading partner ID')).toHaveValue('SYNTP0001');
    await userEvent.clear(change.getByLabelText('Name'));
    await userEvent.type(change.getByLabelText('Name'), 'Synthetic Health Plan A2');
    await click('Save the changes');
    await waitFor(() => expect(change.getByLabelText('Trading partner ID')).toHaveFocus());
    expect(change.getByLabelText('Trading partner ID')).toHaveAccessibleDescription(
      /Give the trading partner ID/,
    );
    answer = () => respond(404, {});
    await click('Save the changes');
    expect(await change.findByRole('alert')).toHaveTextContent('That plan was not found.');
    answer = () => respond(200, changed);
    await click('Save the changes');
    expect(await screen.findByText('Plan SYNPLAN1 is changed.')).toHaveAttribute('role', 'status');
    expect(screen.queryByRole('form', { name: 'Change plan SYNPLAN1' })).toBeNull();
    expect(puts().at(-1)).toEqual({
      url: `/api${PLANS}/SYNPLAN1`,
      body: {
        name: 'Synthetic Health Plan A2',
        fein: '00-0000001',
        trading_partner_id: 'SYNTP0001',
      },
    });
    expect(await screen.findByText('Synthetic Health Plan A2')).toBeInTheDocument();

    // Cancelled, nothing is sent.
    await click('Change SYNPLAN2');
    expect(form('Change plan SYNPLAN2').getByLabelText('Name')).toHaveValue(
      'Synthetic Health Plan B',
    );
    await click('Cancel');
    expect(screen.queryByRole('form', { name: 'Change plan SYNPLAN2' })).toBeNull();
    expect(puts()).toHaveLength(3);
  });

  it('says why the list could not be read', async () => {
    show([() => respond(500, {})]);
    expect(await screen.findByRole('alert')).toHaveTextContent('The plans could not be loaded.');
    cleanup();
    show([() => respond(403, {})]);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Only a policy administrator may set up managed care plans.',
    );
  });

  it('is only for policy administrators, and only they see its link', async () => {
    const { reads } = show([list(A)], { permissions: ['profile:read', 'person:read'] });
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Only a policy administrator may set up managed care plans.',
    );
    expect(
      within(screen.getByRole('navigation')).queryByRole('link', { name: 'Managed care plans' }),
    ).toBeNull();
    expect(reads()).not.toContain(`/api${PLANS}`);
  });
});
