/** What is waiting on a worker (#48). Synthetic people only. */
import { cleanup, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { Tasks } from '../lib/tasks';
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

const ROSA = uuid(1001);
const ANA = uuid(1002);
const LEO = uuid(1003);
const named = (person_id: string, given_name: string | null) => ({
  person_id,
  given_name,
  family_name: given_name && 'Prueba',
});

const TASKS: Tasks = {
  to_decide: [
    {
      application_id: uuid(1101),
      kind: 'snap',
      ...named(ANA, 'Ana'),
      application_date: '2026-10-01',
      waiting_on: 'household',
      decide_by: '2026-10-31',
      may_deny_from: '2026-12-01',
      still_missing: 2,
    },
    {
      application_id: uuid(1102),
      kind: 'snap',
      ...named(LEO, null),
      application_date: '2026-11-20',
      waiting_on: 'agency',
      decide_by: '2026-12-20',
      may_deny_from: null,
      still_missing: 0,
    },
    {
      application_id: uuid(1103),
      kind: 'ltss',
      ...named(ROSA, 'Rosa'),
      application_date: '2026-11-04',
      waiting_on: null,
      decide_by: null,
      may_deny_from: null,
      still_missing: null,
    },
  ],
  notices: [
    {
      application_id: uuid(1103),
      kind: 'ltss',
      ...named(ROSA, 'Rosa'),
      determination_id: uuid(1201),
      month: '2026-11-01',
      outcome: 'fail',
      decided_at: '2026-11-20T15:00:00Z',
      demo: true,
    },
  ],
  changes: [
    {
      application_id: uuid(1104),
      kind: 'msp',
      ...named(ROSA, 'Rosa'),
      determination_id: uuid(1202),
      decided_at: '2026-11-19T15:00:00Z',
      changed_at: '2026-12-02T15:00:00Z',
      changes: 3,
    },
  ],
  renewals: [
    {
      case_id: uuid(1301),
      program: 'non_magi_medicaid',
      kind: 'ltss',
      ...named(ROSA, 'Rosa'),
      renewal_due_date: '2027-01-01',
      application_id: uuid(1103),
    },
    {
      case_id: uuid(1302),
      program: 'magi_medicaid',
      kind: 'magi',
      ...named(ANA, 'Ana'),
      renewal_due_date: '2027-02-01',
      application_id: uuid(1105),
    },
    {
      case_id: uuid(1303),
      program: 'snap',
      kind: 'snap',
      ...named(ANA, 'Ana'),
      renewal_due_date: '2027-03-31',
      application_id: uuid(1101),
      expiration_notice_given_on: '2027-02-10',
    },
  ],
  restorations: [
    {
      application_id: uuid(1501),
      kind: 'snap',
      ...named(ANA, 'Ana'),
      determination_id: uuid(1502),
      month: '2027-02-01',
      decided_at: '2027-03-09T15:00:00Z',
      demo: false,
    },
  ],
  reminders: [
    {
      application_id: uuid(1601),
      kind: 'snap',
      ...named(LEO, 'Leo'),
      case_id: uuid(1602),
      due: '2027-10-15',
    },
  ],
  hearings: [
    {
      application_id: uuid(1701),
      kind: 'msp',
      ...named(LEO, 'Leo'),
      hearing_id: uuid(1711),
      step: 'redecide',
      requested_on: '2026-10-01',
      expedited: false,
      scheduled_for: null,
      decide_by: null,
      on_hold: false,
      redecide_month: '2026-11-01',
      notice_due: true,
      notice_by: null,
      demo: true,
    },
    {
      application_id: uuid(1702),
      kind: 'magi',
      ...named(ANA, 'Ana'),
      hearing_id: uuid(1712),
      step: 'schedule',
      requested_on: '2026-12-01',
      expedited: true,
      scheduled_for: null,
      decide_by: '2026-12-10',
      on_hold: false,
      redecide_month: null,
      notice_due: false,
      notice_by: null,
      demo: false,
    },
    {
      application_id: uuid(1703),
      kind: 'ltss',
      ...named(ANA, 'Ana'),
      hearing_id: uuid(1713),
      step: 'decide',
      requested_on: '2026-11-01',
      expedited: false,
      scheduled_for: '2027-01-15T15:00:00Z',
      decide_by: null,
      on_hold: true,
      redecide_month: null,
      notice_due: true,
      notice_by: '2026-12-31',
      demo: false,
    },
    {
      application_id: uuid(1704),
      kind: 'snap',
      ...named(ANA, 'Ana'),
      hearing_id: uuid(1714),
      step: 'notice',
      requested_on: '2026-10-05',
      expedited: false,
      scheduled_for: null,
      decide_by: null,
      on_hold: false,
      redecide_month: null,
      notice_due: true,
      notice_by: '2026-12-20',
      demo: false,
    },
  ],
  unfinished: [
    {
      submission_key: uuid(1401),
      form: 'one',
      application_date: '2026-11-20',
      saved_at: '2026-12-01T15:30:00Z',
    },
    {
      submission_key: uuid(1402),
      form: 'snap',
      application_date: null,
      saved_at: '2026-12-02T15:00:00Z',
    },
  ],
};

function show(tasks: Tasks = TASKS, permissions = WORKER) {
  stubApi({ permissions, get: { '/v1/tasks': () => respond(200, tasks) } });
  return renderApp('/tasks');
}

const queue = (name: RegExp) =>
  within(screen.getByRole('heading', { level: 2, name }).closest('section') as HTMLElement);

describe('the work waiting', () => {
  it('lists applications to decide, notices to give and changes to decide', async () => {
    const { container } = show();
    await screen.findByRole('heading', { level: 2, name: 'Applications to decide (3)' });

    const decide = queue(/^Applications to decide/);
    const [ana, leo, rosa] = decide.getAllByRole('row').slice(1) as [
      HTMLElement,
      HTMLElement,
      HTMLElement,
    ];
    expect(ana).toHaveTextContent(
      'The household: 2 things asked for in writing. It can be denied from December 1, 2026.',
    );
    expect(within(ana).getByRole('link', { name: 'Ana Prueba' })).toHaveAttribute(
      'href',
      `/people/${ANA}`,
    );
    expect(within(ana).getByRole('link', { name: 'Open the application' })).toHaveAttribute(
      'href',
      `/snap/applications/${uuid(1101)}`,
    );
    expect(leo).toHaveTextContent('No name on record');
    expect(leo).toHaveTextContent('Us: decide by December 20, 2026');
    expect(rosa).toHaveTextContent('Medicaid long-term services and supports');
    expect(rosa).toHaveTextContent('Decide when what it needs is on record.');
    expect(within(rosa).getByRole('link', { name: 'Open the application' })).toHaveAttribute(
      'href',
      `/ltss/applications/${uuid(1103)}`,
    );

    const notices = queue(/^Notices to give/);
    const [notice] = notices.getAllByRole('row').slice(1) as [HTMLElement];
    expect(notice).toHaveTextContent(/DEMO.*November 2026: /);
    expect(within(notice).getByRole('link', { name: 'Open the notice' })).toHaveAttribute(
      'href',
      `/determinations/${uuid(1201)}/notice`,
    );

    const changes = queue(/^Changes to decide/);
    const [change] = changes.getAllByRole('row').slice(1) as [HTMLElement];
    expect(change).toHaveTextContent('Medicare Savings Program');
    expect(change).toHaveTextContent(/3 records changed, the latest .* after the decision of/);
    expect(within(change).getByRole('link', { name: 'Open the application' })).toHaveAttribute(
      'href',
      `/msp/applications/${uuid(1104)}`,
    );

    const renewals = queue(/^Renewals due/);
    const [ltss, magi, snap] = renewals.getAllByRole('row').slice(1) as [
      HTMLElement,
      HTMLElement,
      HTMLElement,
    ];
    expect(ltss).toHaveTextContent('Rosa Prueba');
    expect(ltss).toHaveTextContent('Medicaid long-term services and supports');
    expect(ltss).toHaveTextContent('January 1, 2027');
    expect(within(ltss).getByRole('link', { name: 'Rosa Prueba' })).toHaveAttribute(
      'href',
      `/people/${ROSA}`,
    );
    expect(within(ltss).getByRole('link', { name: 'Decide the renewal' })).toHaveAttribute(
      'href',
      `/ltss/applications/${uuid(1103)}?month=2027-01-01`,
    );
    expect(magi).toHaveTextContent('Ana Prueba');
    expect(magi).toHaveTextContent('Medicaid for children, parents, pregnant people and adults');
    expect(within(magi).getByRole('link', { name: 'Decide the renewal' })).toHaveAttribute(
      'href',
      `/magi/applications/${uuid(1105)}?month=2027-02-01`,
    );
    // SNAP: the household applies again itself; the worker gives the notice that its period ends.
    expect(snap).toHaveTextContent('March 31, 2027 (notice given February 10, 2027)');
    expect(within(snap).getByRole('link', { name: 'Notice of expiration' })).toHaveAttribute(
      'href',
      `/snap/applications/${uuid(1101)}/expiration-notice`,
    );

    // Migrant and seasonal farmworkers halfway through their period: the letter to send (#45).
    const [reminder] = queue(/^Reminder letters to send \(1\)$/)
      .getAllByRole('row')
      .slice(1) as [HTMLElement];
    expect(reminder).toHaveTextContent('Leo Prueba');
    expect(reminder).toHaveTextContent('October 15, 2027');
    expect(within(reminder).getByRole('link', { name: 'Reminder letter' })).toHaveAttribute(
      'href',
      `/snap/applications/${uuid(1601)}/migrant-reminder`,
    );

    // Saved to finish later: no names here, and a way to where they are finished.
    const unfinished = queue(/^Unfinished applications \(2\)$/);
    const [first, second] = unfinished.getAllByRole('row').slice(1);
    expect(first).toHaveTextContent(/^Several programsNovember 20, 2026December 1, 2026 at 10:30/);
    expect(second).toHaveTextContent(/^SNAPNot entered yet/);
    expect(
      unfinished.getByRole('link', { name: 'Open the unfinished applications' }),
    ).toHaveAttribute('href', '/apply/unfinished');

    expect(screen.getByRole('link', { name: 'Work waiting' })).toHaveAttribute('href', '/tasks');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says when nothing is waiting', async () => {
    show({
      to_decide: [],
      notices: [],
      changes: [],
      renewals: [],
      restorations: [],
      reminders: [],
      hearings: [],
      unfinished: [],
    });
    expect(await screen.findByText('Every application is decided.')).toBeInTheDocument();
    expect(screen.getByText('Every notice is recorded as given.')).toBeInTheDocument();
    expect(screen.getByText('Nothing has changed since the latest decisions.')).toBeInTheDocument();
    expect(screen.getByText('No renewal is due within its notice lead time.')).toBeInTheDocument();
    expect(screen.getByText('No month is waiting to be restored.')).toBeInTheDocument();
    expect(screen.getByText('No reminder letter is due this month.')).toBeInTheDocument();
    expect(screen.getByText('No hearing is waiting.')).toBeInTheDocument();
    expect(screen.getByText('No application is waiting to be finished.')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Open the unfinished applications' })).toBeNull();
  });

  it('is in Spanish too', async () => {
    await i18n.changeLanguage('es');
    show();
    expect(
      await screen.findByRole('heading', { level: 2, name: 'Solicitudes por decidir (3)' }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/El hogar: se le pidieron 2 cosas por escrito/, { exact: false }),
    ).toBeInTheDocument();
  });

  it('restores a month owed before an application, and says what was found', async () => {
    const restored = {
      restoration_id: uuid(1503),
      benefit_month: '2027-02-01',
      restorable: true,
      restored_amount: '306.00',
      reason: 'agency_error',
      demo: false,
    };
    let reads = 0;
    const { posts } = stubApi({
      permissions: WORKER,
      // Once restored, the month is no longer owed: the list is read again and shows that.
      get: {
        '/v1/tasks': () => respond(200, reads++ === 0 ? TASKS : { ...TASKS, restorations: [] }),
      },
      post: () => respond(201, restored),
    });
    const { container } = renderApp('/tasks');
    await screen.findByRole('heading', { level: 2, name: 'Months to restore (1)' });
    const owed = queue(/^Months to restore/);
    const [row] = owed.getAllByRole('row').slice(1) as [HTMLElement];
    expect(row).toHaveTextContent('Ana Prueba');
    expect(row).toHaveTextContent('February 2027, the month the new period should have begun.');
    expect(await axeViolations(container)).toEqual([]);

    await userEvent.click(within(row).getByRole('button', { name: 'Restore February 2027' }));
    expect(await screen.findByRole('status')).toHaveTextContent('February 2027: $306 restored.');
    await screen.findByRole('heading', { level: 2, name: 'Months to restore (0)' });
    expect(posts()).toEqual([
      expect.objectContaining({
        url: `/api/v1/snap/applications/${uuid(1501)}/restoration`,
        body: { benefit_month: '2027-02-01' },
      }),
    ]);
  });

  it('says why nothing was restored', async () => {
    stubApi({
      permissions: WORKER,
      get: { '/v1/tasks': () => respond(200, TASKS) },
      post: () =>
        respond(201, {
          restoration_id: uuid(1503),
          benefit_month: '2027-02-01',
          restorable: false,
          restored_amount: '0.00',
          reason: 'no_difference',
          demo: false,
        }),
    });
    renderApp('/tasks');
    await userEvent.click(await screen.findByRole('button', { name: 'Restore February 2027' }));
    expect(await screen.findByRole('status')).toHaveTextContent(
      'February 2027: nothing restored (the household got what it was owed).',
    );
  });

  it('offers to restore only to those who may decide', async () => {
    show(TASKS, ['determination:read']);
    await screen.findByRole('heading', { level: 2, name: 'Months to restore (1)' });
    expect(screen.queryByRole('button', { name: /^Restore/ })).not.toBeInTheDocument();
  });

  it('lists the hearings to schedule, to decide and to decide again', async () => {
    const { container } = show(TASKS, [...WORKER, 'hearing:record']);
    await screen.findByRole('heading', { level: 2, name: 'Hearings (4)' });
    const [again, day, officer, tell] = queue(/^Hearings/)
      .getAllByRole('row')
      .slice(1) as [HTMLElement, HTMLElement, HTMLElement, HTMLElement];
    expect(again).toHaveTextContent('A new decision for November 2026');
    expect(within(again).getByRole('link', { name: 'Open the application' })).toHaveAttribute(
      'href',
      `/msp/applications/${uuid(1701)}?month=2026-11-01`,
    );
    expect(day).toHaveTextContent('December 1, 2026 (expedited)December 10, 2026');
    expect(day).toHaveTextContent('A day for the hearing.');
    expect(await within(day).findByRole('link', { name: 'Open the hearing' })).toHaveAttribute(
      'href',
      `/hearings/${uuid(1712)}`,
    );
    expect(officer).toHaveTextContent('Not known while a delay goes on');
    expect(officer).toHaveTextContent('Set for January 15, 2027 at 10:00');
    expect(officer).toHaveTextContent(
      'The household to be told of the day. To be given by December 31, 2026.',
    );
    expect(again).toHaveTextContent('The household to be told how it ended.');
    expect(day).not.toHaveTextContent('to be told');
    expect(tell).toHaveTextContent(
      'The household to be told how it ended. To be given by December 20, 2026.',
    );
    expect(await axeViolations(container)).toEqual([]);
  });

  it('leads to a hearing only for who may open it', async () => {
    show();
    await screen.findByRole('heading', { level: 2, name: 'Hearings (4)' });
    expect(screen.queryByRole('link', { name: 'Open the hearing' })).not.toBeInTheDocument();
  });

  it('says when it cannot be loaded', async () => {
    stubApi({ permissions: WORKER });
    renderApp('/tasks');
    expect(await screen.findByText(/The work waiting could not be loaded/)).toBeInTheDocument();
  });

  it('is only for those who may see decisions', async () => {
    show(TASKS, ['person:read', 'person:write']);
    expect(await screen.findByText(/can't see the work waiting/)).toBeInTheDocument();
  });
});
