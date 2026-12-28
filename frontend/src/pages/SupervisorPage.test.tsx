/** The supervisor's dashboard (ADR 0011, #339). Synthetic staff and ids only. */
import { cleanup, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { WorkerActivity, WorkerEvents } from '../lib/supervisor';
import { uuid } from '../test/decisions';
import { renderApp, respond, stubApi, WORKER } from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

const SUPERVISOR = ['profile:read', 'determination:read', 'worker_activity:read'];
const ACTIVITY_PATH = '/v1/supervisor/worker-activity';
const WORKER_ONE = uuid(3001);
const WORKER_TWO = uuid(3002);
const PERSON = uuid(3101);
const OTHER = uuid(3102);
const events = (before = '') =>
  `${ACTIVITY_PATH}/${WORKER_ONE}/events?since=2026-11-23&until=2026-12-22${before}`;

const ACTIVITY: WorkerActivity = {
  since: '2026-11-23',
  until: '2026-12-22',
  workers: [
    {
      staff_id: WORKER_ONE,
      username: 'worker1',
      roles: ['eligibility_worker'],
      last_seen_at: '2026-12-22T14:00:00Z',
      applications_filed: 4,
      decisions_made: 6,
      notices_given: 5,
      records_changed: 9,
      people_opened: 7,
      first_decisions: 3,
      days_to_decide_average: 12.333,
      days_to_decide_longest: 20,
    },
    {
      staff_id: WORKER_TWO,
      username: null,
      roles: ['supervisor'],
      last_seen_at: '2026-12-01T14:00:00Z',
      applications_filed: 0,
      decisions_made: 0,
      notices_given: 0,
      records_changed: 0,
      people_opened: 0,
      first_decisions: 0,
      days_to_decide_average: null,
      days_to_decide_longest: null,
    },
  ],
  waiting: [
    { queue: 'to_decide', count: 3, oldest: '2026-10-01' },
    { queue: 'notices', count: 0, oldest: null },
    { queue: 'changes', count: 0, oldest: null },
    { queue: 'renewals', count: 1, oldest: '2027-01-01' },
    { queue: 'restorations', count: 0, oldest: null },
    { queue: 'reminders', count: 0, oldest: null },
    { queue: 'hearings', count: 0, oldest: null },
    { queue: 'unfinished', count: 2, oldest: '2026-11-20' },
  ],
};

const EVENTS: WorkerEvents = {
  staff_id: WORKER_ONE,
  username: 'worker1',
  since: '2026-11-23',
  until: '2026-12-22',
  events: [
    {
      event_id: uuid(3201),
      seq: 41,
      occurred_at: '2026-12-21T15:00:00Z',
      action: 'read',
      purpose: 'break_the_glass',
      reason: 'Hearing tomorrow',
      outcome: 'success',
      resource_type: 'person',
      resource_ids: [PERSON, OTHER],
      subject_person_ids: [PERSON, OTHER],
      data_classes: ['pii', 'ssa'],
    },
    {
      event_id: uuid(3202),
      seq: 40,
      occurred_at: '2026-12-20T15:00:00Z',
      action: 'search',
      purpose: 'eligibility_determination',
      reason: null,
      outcome: 'denied',
      resource_type: 'person_identifier',
      resource_ids: [uuid(3301)],
      subject_person_ids: [],
      data_classes: [],
    },
  ],
  next_before: 40,
};

const rowsOf = (name: RegExp) =>
  within(screen.getByRole('table', { name })).getAllByRole('row').slice(1);

describe("the supervisor's dashboard", () => {
  it("shows each worker's counts and what is waiting, and links to each worker", async () => {
    stubApi({ permissions: SUPERVISOR, get: { [ACTIVITY_PATH]: () => respond(200, ACTIVITY) } });
    const { container } = renderApp('/supervisor');
    await screen.findByRole('heading', { level: 2, name: 'What each worker did' });
    expect(screen.getByText('From November 23, 2026 through December 22, 2026.')).toBeVisible();

    const [one, two] = rowsOf(/^What each worker did$/) as [HTMLElement, HTMLElement];
    expect(
      within(one)
        .getAllByRole('cell')
        .map((c) => c.textContent),
    ).toEqual([
      'worker1Eligibility worker. Last seen December 22, 2026 at 9:00 AM.',
      '4',
      '6',
      '5',
      '9',
      '7',
      '12.3 days on average for 3 first decisions, at most 20',
    ]);
    expect(within(one).getByRole('link', { name: 'worker1' })).toHaveAttribute(
      'href',
      `/supervisor/workers/${WORKER_ONE}?since=2026-11-23&until=2026-12-22`,
    );
    expect(two).toHaveTextContent('No user name on recordSupervisor.');
    expect(two).toHaveTextContent('No first decision');

    const waiting = rowsOf(/^What is waiting, statewide$/);
    expect(waiting.map((row) => row.textContent)).toEqual([
      'Applications to decide (by the day filed)3October 1, 2026',
      'Notices to give (by the day decided)0Nothing waiting',
      'Changes to decide (by the day changed)0Nothing waiting',
      'Renewals due (by the day due)1January 1, 2027',
      'Months to restore (by the day decided)0Nothing waiting',
      'Reminder letters to send (by the day due)0Nothing waiting',
      'Hearings (by the day asked for)0Nothing waiting',
      'Unfinished applications (by the day filed, or else saved)2November 20, 2026',
    ]);
    expect(screen.getByRole('link', { name: 'Open the work waiting' })).toHaveAttribute(
      'href',
      '/tasks',
    );
    expect(screen.getByRole('link', { name: "Supervisor's dashboard" })).toHaveAttribute(
      'href',
      '/supervisor',
    );
    expect(await axeViolations(container)).toEqual([]);
  });

  it('shows the days asked for, and says when they cannot be shown', async () => {
    const { asked } = stubApi({
      permissions: SUPERVISOR,
      get: {
        [ACTIVITY_PATH]: () => respond(200, ACTIVITY),
        [`${ACTIVITY_PATH}?since=2026-12-01&until=2026-12-15`]: () =>
          respond(200, { ...ACTIVITY, since: '2026-12-01', until: '2026-12-15', workers: [] }),
        [`${ACTIVITY_PATH}?since=2026-01-01&until=2026-12-15`]: () =>
          respond(422, { detail: 'period_too_long' }),
      },
    });
    renderApp('/supervisor');
    const since = await screen.findByLabelText('First day');
    expect(since).toHaveValue('2026-11-23');
    await userEvent.clear(since);
    await userEvent.type(since, '2026-12-01');
    const until = screen.getByLabelText('Last day');
    await userEvent.clear(until);
    await userEvent.type(until, '2026-12-15');
    await userEvent.click(screen.getByRole('button', { name: 'Show these days' }));
    expect(
      await screen.findByText('From December 1, 2026 through December 15, 2026.'),
    ).toBeVisible();
    expect(screen.getByText('No worker has signed in yet.')).toBeVisible();

    const first = screen.getByLabelText('First day');
    await userEvent.clear(first);
    await userEvent.type(first, '2026-01-01');
    await userEvent.click(screen.getByRole('button', { name: 'Show these days' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Those days can't be shown: the first day has to come before the last",
    );
    // Refused in the browser: the API isn't asked, and what was typed stays to be corrected.
    expect(screen.getByLabelText('First day')).toHaveValue('2026-01-01');
    expect(asked().filter((url) => url.includes('worker-activity'))).toEqual([
      `/api${ACTIVITY_PATH}`,
      `/api${ACTIVITY_PATH}?since=2026-12-01&until=2026-12-15`,
    ]);
  });

  it('keeps the form when the API refuses the days in the address', async () => {
    stubApi({
      permissions: SUPERVISOR,
      get: {
        [`${ACTIVITY_PATH}?since=2026-01-01&until=2026-12-15`]: () =>
          respond(422, { detail: 'period_too_long' }),
      },
    });
    renderApp('/supervisor?since=2026-01-01&until=2026-12-15');
    expect(await screen.findByRole('alert')).toHaveTextContent("Those days can't be shown");
    expect(screen.getByLabelText('First day')).toHaveValue('2026-01-01');
    expect(screen.getByRole('button', { name: 'Show these days' })).toBeEnabled();
  });

  it('is in Spanish too', async () => {
    await i18n.changeLanguage('es');
    stubApi({ permissions: SUPERVISOR, get: { [ACTIVITY_PATH]: () => respond(200, ACTIVITY) } });
    renderApp('/supervisor');
    await screen.findByRole('heading', { level: 2, name: 'Lo que hizo cada trabajador' });
    const [one] = rowsOf(/^Lo que hizo cada trabajador$/) as [HTMLElement];
    expect(one).toHaveTextContent(
      '12,3 días en promedio para 3 primeras decisiones, como máximo 20',
    );
    expect(screen.getByRole('link', { name: 'Panel de supervisión' })).toBeVisible();
  });

  it('is only for supervisors, and only they see the link to it', async () => {
    stubApi({ permissions: WORKER, get: { [ACTIVITY_PATH]: () => respond(200, ACTIVITY) } });
    renderApp('/supervisor');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Your account can't see the supervisor's dashboard.",
    );
    expect(screen.queryByRole('link', { name: "Supervisor's dashboard" })).toBeNull();
  });

  it('says when it cannot be loaded', async () => {
    stubApi({ permissions: SUPERVISOR, get: { [ACTIVITY_PATH]: () => respond(500, {}) } });
    renderApp('/supervisor');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The dashboard could not be loaded.',
    );
  });
});

describe("one worker's actions", () => {
  it('lists each action by id, a page at a time', async () => {
    const { asked } = stubApi({
      permissions: SUPERVISOR,
      get: {
        [events()]: () => respond(200, EVENTS),
        [events('&before=40')]: () => respond(200, { ...EVENTS, events: [], next_before: null }),
      },
    });
    const { container } = renderApp(
      `/supervisor/workers/${WORKER_ONE}?since=2026-11-23&until=2026-12-22`,
    );
    await screen.findByRole('heading', { level: 2, name: 'What worker1 did' });
    const [glass, search] = rowsOf(/^What worker1 did$/) as [HTMLElement, HTMLElement];
    expect(
      within(glass)
        .getAllByRole('cell')
        .map((c) => c.textContent),
    ).toEqual([
      'December 21, 2026 at 10:00 AM',
      'Read 2 records of personKinds of data: personally identifiable information, Social Security data.',
      'Emergency access (reason required)Reason given: Hearing tomorrow',
      'Done',
      `${PERSON.slice(-12)}${OTHER.slice(-12)}`,
    ]);
    expect(
      within(glass).getByRole('link', { name: `The record of person ${PERSON.slice(-12)}` }),
    ).toHaveAttribute('href', `/people/${PERSON}`);
    expect(
      within(search)
        .getAllByRole('cell')
        .map((c) => c.textContent),
    ).toEqual([
      'December 20, 2026 at 10:00 AM',
      'Searched 1 record of person_identifier',
      'Eligibility determination',
      'Refused',
      'Nobody',
    ]);
    expect(screen.getByRole('link', { name: 'Back to the dashboard' })).toHaveAttribute(
      'href',
      '/supervisor?since=2026-11-23&until=2026-12-22',
    );
    expect(screen.queryByRole('link', { name: 'Newest actions' })).toBeNull();
    expect(await axeViolations(container)).toEqual([]);

    await userEvent.click(screen.getByRole('link', { name: 'Older actions' }));
    expect(await screen.findByText('Nothing in these days.')).toBeVisible();
    expect(screen.queryByRole('link', { name: 'Older actions' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Newest actions' })).toHaveAttribute(
      'href',
      `/supervisor/workers/${WORKER_ONE}?since=2026-11-23&until=2026-12-22`,
    );
    expect(asked().filter((url) => url.includes('/events'))).toEqual([
      `/api${events()}`,
      `/api${events('&before=40')}`,
    ]);
  });

  it('is in Spanish too', async () => {
    await i18n.changeLanguage('es');
    stubApi({ permissions: SUPERVISOR, get: { [events()]: () => respond(200, EVENTS) } });
    renderApp(`/supervisor/workers/${WORKER_ONE}?since=2026-11-23&until=2026-12-22`);
    await screen.findByRole('heading', { level: 2, name: 'Lo que hizo worker1' });
    const [glass] = rowsOf(/^Lo que hizo worker1$/) as [HTMLElement];
    expect(glass).toHaveTextContent('Leyó 2 registros de person');
    expect(glass).toHaveTextContent('Motivo dado: Hearing tomorrow');
  });

  it('says when nobody with that id has signed in', async () => {
    stubApi({
      permissions: SUPERVISOR,
      get: { [`${ACTIVITY_PATH}/${WORKER_TWO}/events`]: () => respond(404, {}) },
    });
    renderApp(`/supervisor/workers/${WORKER_TWO}`);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'No worker with this id has signed in.',
    );
  });

  it('is only for supervisors', async () => {
    stubApi({ permissions: WORKER, get: { [events()]: () => respond(200, EVENTS) } });
    renderApp(`/supervisor/workers/${WORKER_ONE}?since=2026-11-23&until=2026-12-22`);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Your account can't see the supervisor's dashboard.",
    );
  });
});
