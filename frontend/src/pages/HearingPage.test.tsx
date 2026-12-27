import { cleanup, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { Delays } from '../lib/delays';
import type { HearingOfficerView } from '../lib/hearings';
import { fakeManager } from '../test/fakeAuth';
import { ASSISTER, renderApp, respond, stubApi, WORKER } from '../test/intake';

const HEARING_ID = '00000000-0000-4000-8000-000000000201';
const DETERMINATION_ID = '00000000-0000-4000-8000-000000000115';
const PATH = `/hearings/${HEARING_ID}`;
const OFFICER = ['profile:read', 'determination:read', 'determination:replay', 'hearing:decide'];

const VIEW: HearingOfficerView['view'] = {
  request: {
    id: HEARING_ID,
    program: 'msp',
    person_id: '00000000-0000-4000-8000-000000000001',
    application_id: '00000000-0000-4000-8000-000000000002',
    determination_id: DETERMINATION_ID,
    requested_on: '2026-11-20',
    channel: 'phone',
    reason: 'disagree with the income used',
    continued_benefits_elected: true,
    expedited: false,
    created_at: '2026-11-20T10:00:00Z',
    created_by: 'worker-0001',
  },
  schedule: null,
  decision: null,
};

const NO_DELAYS: Delays = {
  deadline: 'medicaid_hearing',
  reasons: [{ reason: 'delay_requested', citation: '42 CFR 431.244(f)(4)(i)(A)' }],
  delays: [],
};

const REPLAY: HearingOfficerView['replay'] = {
  determination_id: DETERMINATION_ID,
  identical: true,
  outcome: 'pass',
  original_outcome: 'pass',
  code_changed: false,
  differences: [],
};

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

const stub = (view = VIEW, replay = REPLAY, post = () => respond(201, { outcome: 'upheld' })) =>
  stubApi({
    permissions: OFFICER,
    get: {
      [`/v1${PATH}/officer-view`]: () => respond(200, { view, replay }),
      [`/v1${PATH}/delays`]: () => respond(200, NO_DELAYS),
    },
    post,
  });

describe('the hearing officer view', () => {
  it('shows the request and the replay result', async () => {
    stub();
    renderApp(PATH);
    expect(await screen.findByText('msp')).toBeInTheDocument();
    expect(screen.getByText('2026-11-20')).toBeInTheDocument();
    expect(screen.getByText('disagree with the income used')).toBeInTheDocument();
    expect(
      screen.getByText('Yes. Replaying the decision today gives exactly the same trace.'),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Back to the decision' })).toHaveAttribute(
      'href',
      `/determinations/${DETERMINATION_ID}`,
    );
  });

  it('says when the replay differs', async () => {
    stub(VIEW, {
      ...REPLAY,
      identical: false,
      code_changed: true,
      differences: ['$.outcome'],
    });
    renderApp(PATH);
    expect(
      await screen.findByText('No. Replaying the decision today gives a different trace.'),
    ).toBeInTheDocument();
    expect(
      screen.getByText('The rules or the release have changed since this was decided.'),
    ).toBeInTheDocument();
    expect(screen.getByText('$.outcome')).toBeInTheDocument();
  });

  it('shows the decision once made, instead of the decide form', async () => {
    stub({
      ...VIEW,
      decision: {
        id: 'd1',
        hearing_request_id: HEARING_ID,
        outcome: 'upheld',
        decided_on: '2026-12-01',
        rationale: null,
        redecide_application_id: null,
        redecide_month: null,
        created_at: '2026-12-01T10:00:00Z',
        created_by: 'officer-0001',
      },
    });
    renderApp(PATH);
    expect(await screen.findByText('Decided Upheld on 2026-12-01.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Record the decision' })).not.toBeInTheDocument();
  });

  it('decides the hearing', async () => {
    const { posts } = stub();
    renderApp(PATH);
    await screen.findByText('disagree with the income used');
    await userEvent.click(screen.getByRole('button', { name: 'Record the decision' }));
    const [sent] = posts();
    expect(sent?.body).toMatchObject({ outcome: 'upheld' });
  });

  it('needs the month to redecide for a reversal', async () => {
    stub();
    renderApp(PATH);
    await screen.findByText('disagree with the income used');
    await userEvent.selectOptions(
      screen.getByLabelText('Outcome'),
      screen.getByRole('option', { name: 'Reversed' }),
    );
    expect(screen.getByLabelText('Month to redecide')).toBeInTheDocument();
  });

  it('reverses with a month to redecide and a rationale', async () => {
    const { posts } = stub();
    renderApp(PATH);
    await screen.findByText('disagree with the income used');
    await userEvent.selectOptions(
      screen.getByLabelText('Outcome'),
      screen.getByRole('option', { name: 'Reversed' }),
    );
    await userEvent.type(screen.getByLabelText('Month to redecide'), '2027-01');
    await userEvent.type(screen.getByLabelText('Rationale (optional)'), 'income was miscounted');
    await userEvent.click(screen.getByRole('button', { name: 'Record the decision' }));
    const [sent] = posts();
    expect(sent?.body).toMatchObject({
      outcome: 'reversed',
      redecide_month: '2027-01-01',
      rationale: 'income was miscounted',
    });
  });

  it('dismisses it when the household did not appear', async () => {
    const { posts } = stub();
    renderApp(PATH);
    await screen.findByText('disagree with the income used');
    await userEvent.selectOptions(
      screen.getByLabelText('Outcome'),
      'Dismissed: the household did not appear',
    );
    await userEvent.click(screen.getByRole('button', { name: 'Record the decision' }));
    expect(posts()[0]?.body).toMatchObject({ outcome: 'no_show' });
  });

  it('shows the officer the delays on record, and lets nobody but staff record one', async () => {
    stub();
    renderApp(PATH);
    expect(await screen.findByText('None recorded.')).toBeInTheDocument();
    expect(screen.queryByLabelText('Why it is late')).not.toBeInTheDocument();
  });

  it('explains a 409 as already decided', async () => {
    stub(VIEW, REPLAY, () => respond(409, { detail: [{ type: 'already_decided' }] }));
    renderApp(PATH);
    await screen.findByText('disagree with the income used');
    await userEvent.click(screen.getByRole('button', { name: 'Record the decision' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'This hearing has already been decided.',
    );
  });
});

describe('who may see it', () => {
  it('asks a signed-out visitor to sign in', async () => {
    stub();
    renderApp(PATH, fakeManager());
    expect(await screen.findByText(/^Sign in to see this hearing/)).toBeInTheDocument();
  });

  it.each([
    ['an assister', ASSISTER],
    ['staff who neither decide hearings nor record them', WORKER],
  ])('refuses %s', async (_, permissions) => {
    stubApi({ permissions });
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent('Your account cannot see hearings.');
  });

  it('shows who records hearings the request and its delays, never the replay or a decision to make', async () => {
    const { reads } = stubApi({
      permissions: [...WORKER, 'hearing:record'],
      get: {
        [`/v1${PATH}`]: () => respond(200, VIEW),
        [`/v1${PATH}/delays`]: () => respond(200, NO_DELAYS),
      },
    });
    renderApp(PATH);
    expect(await screen.findByLabelText('Why it is late')).toBeInTheDocument();
    expect(screen.getByText('disagree with the income used')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Record the decision' })).not.toBeInTheDocument();
    expect(reads()).not.toContain(`/api/v1${PATH}/officer-view`);
  });

  it('tells staff when there is no such hearing', async () => {
    stubApi({ permissions: [...WORKER, 'hearing:record'] });
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'There is no hearing with this number.',
    );
  });

  it('explains a 404', async () => {
    stubApi({
      permissions: OFFICER,
      get: { [`/v1${PATH}/officer-view`]: () => respond(404, {}) },
    });
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'There is no hearing with this number.',
    );
  });
});
