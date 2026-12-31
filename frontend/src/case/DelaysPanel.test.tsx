/** Recording why a deadline was missed, on a Medicaid application and on a hearing (#367). */
import { cleanup, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { Delay, Delays } from '../lib/delays';
import { renderApp, respond, stubApi, WORKER } from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';
import { COUPLE, MSP_APPLICATION, MSP_APPLICATION_ID, ROSA, TOMAS } from '../test/ssi';

const PATH = `/msp/applications/${MSP_APPLICATION_ID}`;
const DELAYS = `/v1/medicaid/applications/${MSP_APPLICATION_ID}/delays`;
const HEARING = '00000000-0000-4000-8000-000000000201';

const OPEN: Delay = {
  id: 'd1',
  person_id: null,
  reason: 'applicant_action',
  began_on: '2026-11-10',
  ended_on: null,
};
const OF_APPLICATION: Delays = {
  deadline: 'medicaid_application',
  reasons: [
    { reason: 'applicant_action', citation: '42 CFR 435.912(e)(1)' },
    { reason: 'emergency', citation: '42 CFR 435.912(e)(2)' },
  ],
  delays: [],
};
const OF_SNAP: Delays = {
  deadline: 'snap_hearing',
  reasons: [{ reason: 'postponement', citation: '7 CFR 273.15(c)(4)' }],
  delays: [],
};

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

function onApplication({
  delays = [] as Delay[],
  post = () => respond(201, OF_APPLICATION),
  application = MSP_APPLICATION,
  permissions = [...WORKER, 'evidence:record'],
} = {}) {
  const stubbed = stubApi({
    permissions,
    post,
    get: {
      [`/v1${PATH}`]: () => respond(200, application),
      [`/v1${PATH}/determinations`]: () => respond(200, []),
      [`/v1${PATH}/answers`]: () => respond(200, { people: [], figures_reported: true }),
      [DELAYS]: () => respond(200, { ...OF_APPLICATION, delays }),
    },
  });
  return { ...stubbed, ...renderApp(PATH) };
}

function onHearing(delays: Delay[] = [], post = () => respond(201, OF_SNAP)) {
  const request = {
    id: HEARING,
    program: 'snap',
    determination_id: 'x',
    requested_on: '2026-11-20',
    channel: 'phone',
    continued_benefits_elected: true,
  };
  const stubbed = stubApi({
    permissions: [...WORKER, 'hearing:record'],
    post,
    get: {
      [`/v1/hearings/${HEARING}`]: () =>
        respond(200, { request, schedule: null, decision: null, written: [], reopenings: [] }),
      [`/v1/hearings/${HEARING}/delays`]: () => respond(200, { ...OF_SNAP, delays }),
    },
  });
  return { ...stubbed, ...renderApp(`/hearings/${HEARING}`) };
}

const press = (name: string | RegExp) => userEvent.click(screen.getByRole('button', { name }));

describe('why a Medicaid application is late', () => {
  it('is recorded for a reason the law names, and then shown', async () => {
    const { posts, container } = onApplication({
      post: () => respond(201, { ...OF_APPLICATION, delays: [OPEN] }),
    });
    const reason = await screen.findByLabelText('Why it is late');
    expect(screen.getByText('None recorded.')).toBeInTheDocument();
    // One person applies, so nobody is asked whom it concerns.
    expect(screen.queryByLabelText('Whom it concerns')).not.toBeInTheDocument();
    await userEvent.selectOptions(reason, 'applicant_action');
    await userEvent.type(screen.getByLabelText('The day the delay began'), '2026-11-10');
    await press('Record the delay');
    expect(await screen.findByText('Recorded.')).toBeInTheDocument();
    expect(posts()).toEqual([
      expect.objectContaining({
        url: `/api${DELAYS}`,
        body: { reason: 'applicant_action', began_on: '2026-11-10' },
      }),
    ]);
    expect(screen.getByText(/since November 10, 2026, and it goes on/)).toBeInTheDocument();
    expect(reason).toHaveValue('');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('can concern one of the people applying', async () => {
    const only: Delay = { ...OPEN, person_id: TOMAS, ended_on: '2026-11-20' };
    const { posts } = onApplication({ application: COUPLE, delays: [only] });
    await userEvent.selectOptions(await screen.findByLabelText('Why it is late'), 'emergency');
    expect(
      screen.getByText(/\(Tomás Prueba\): from November 10, 2026 to November 20, 2026/),
    ).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText('Whom it concerns'), ROSA);
    await userEvent.type(screen.getByLabelText('The day the delay began'), '2026-11-10');
    await userEvent.type(screen.getByLabelText('The day it ended'), '2026-11-12');
    await press('Record the delay');
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]?.body).toEqual({
      reason: 'emergency',
      began_on: '2026-11-10',
      ended_on: '2026-11-12',
      person_id: ROSA,
    });
  });

  it('needs a reason and the day it began', async () => {
    const { posts } = onApplication();
    await screen.findByLabelText('Why it is late');
    await press('Record the delay');
    expect(screen.getByRole('alert')).toHaveTextContent('Choose why it is late');
    expect(posts()).toEqual([]);
  });

  it('ends, or is marked as recorded in error', async () => {
    const { posts } = onApplication({ delays: [OPEN] });
    const day = await screen.findByLabelText(/^The day this ended/);
    await press('Record that it ended');
    expect(posts()).toEqual([]); // not without a day
    await userEvent.type(day, '2026-11-20');
    await press('Record that it ended');
    await screen.findByText('None recorded.');
    expect(posts()[0]).toMatchObject({
      url: `/api${DELAYS}/d1/end`,
      body: { ended_on: '2026-11-20' },
    });
  });

  it('is retracted', async () => {
    const { posts } = onApplication({ delays: [OPEN] });
    await screen.findByLabelText('Why it is late');
    await press(/^Recorded in error/);
    expect(posts()).toHaveLength(0);
    await press(/^Yes: Recorded in error/);
    await screen.findByText('None recorded.');
    expect(posts()[0]?.url).toBe(`/api${DELAYS}/d1/retraction`);
  });

  it.each([
    [422, { detail: [{ type: 'before_start' }] }, 'The delay cannot begin before'],
    [401, {}, 'Your sign-in expired'],
    [403, {}, 'not allowed to record this'],
    [404, {}, 'no longer on record'],
    [500, {}, 'This could not be recorded'],
  ])('says why it was refused (%s)', async (status, body, words) => {
    onApplication({ delays: [OPEN], post: () => respond(status, body) });
    await screen.findByLabelText('Why it is late');
    await press(/^Recorded in error/);
    await press(/^Yes: Recorded in error/);
    expect(await screen.findByRole('alert')).toHaveTextContent(words);
    expect(screen.queryByText('Recorded.')).not.toBeInTheDocument();
  });

  it('is not shown to who records no evidence', async () => {
    const { reads } = onApplication({ permissions: WORKER });
    await screen.findByText('Rosa Prueba (applicant)');
    expect(screen.queryByText('Delays the law excuses')).not.toBeInTheDocument();
    expect(reads()).not.toContain(`/api${DELAYS}`);
  });
});

describe('a SNAP hearing the household had postponed', () => {
  const MOVED: Delay = { ...OPEN, reason: 'postponement', ended_on: '2026-11-20' };

  it('asks for the day it was set for and the day it was put off to', async () => {
    const { posts } = onHearing([], () => respond(201, { ...OF_SNAP, delays: [MOVED] }));
    await userEvent.selectOptions(await screen.findByLabelText('Why it is late'), 'postponement');
    await userEvent.type(screen.getByLabelText('The day the hearing was set for'), '2026-11-10');
    await userEvent.type(screen.getByLabelText('The day it was put off to'), '2026-11-20');
    await press('Record the delay');
    // It has one postponement, so there is nothing more to record.
    await waitFor(() => expect(screen.queryByLabelText('Why it is late')).toBeNull());
    expect(posts()[0]).toMatchObject({
      url: `/api/v1/hearings/${HEARING}/delays`,
      body: { reason: 'postponement', began_on: '2026-11-10', ended_on: '2026-11-20' },
    });
    expect(screen.getByRole('button', { name: /^Recorded in error/ })).toBeInTheDocument();
  });

  it('is not sent without the day it was put off to', async () => {
    const { posts } = onHearing([]);
    await userEvent.selectOptions(await screen.findByLabelText('Why it is late'), 'postponement');
    await userEvent.type(screen.getByLabelText('The day the hearing was set for'), '2026-11-10');
    await press('Record the delay');
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(posts()).toHaveLength(0);
  });

  it('is in Spanish too', async () => {
    await i18n.changeLanguage('es');
    const { container } = onHearing([MOVED]);
    expect(
      await screen.findByText(/del 10 de noviembre de 2026 al 20 de noviembre de 2026/),
    ).toBeInTheDocument();
    expect(screen.getByText('El hogar pidió aplazar la audiencia')).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });
});
