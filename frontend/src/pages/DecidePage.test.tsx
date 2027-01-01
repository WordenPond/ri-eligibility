import {
  act,
  cleanup,
  screen,
  waitFor,
  waitForElementToBeRemoved,
  within,
} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import { APPLICATION, APPROVED, CLOCK, DECISION_ID, OVERDUE_CLOCK } from '../test/decisions';
import { fakeManager } from '../test/fakeAuth';
import {
  APPLICATION_ID,
  ASSISTER,
  BEFORE_SIGN_IN,
  button,
  click,
  fillToReview,
  renderApp,
  renderForm,
  respond,
  stubApi,
  WORKER,
} from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';

const PATH = `/snap/applications/${APPLICATION_ID}`;

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
  await i18n.changeLanguage('en');
});

const stub = (post?: () => Promise<unknown>, decisions: unknown[] = [], clock: unknown = CLOCK) =>
  stubApi({
    permissions: WORKER,
    post: post ?? (() => respond(201, APPROVED)),
    get: {
      [`/v1${PATH}`]: () => respond(200, APPLICATION),
      [`/v1/determinations/${DECISION_ID}`]: () => respond(200, APPROVED),
      [`/v1${PATH}/determinations`]: () => respond(200, decisions),
      [`/v1${PATH}/clock`]: () => respond(200, clock),
      [`/v1/determinations/${DECISION_ID}/notice/given`]: () => respond(200, []),
    },
  });
/** Waits for the past-decisions fetch to settle too, so its state update lands inside `act`. */
async function loaded() {
  const button = await screen.findByRole('button', { name: /^Deci(de now|dir ahora)$/ });
  const stillLoading = () =>
    screen.queryByText(/^(Loading the decisions…|Cargando las decisiones…)$/);
  if (stillLoading()) await waitForElementToBeRemoved(stillLoading);
  return button;
}

describe('deciding an application', () => {
  it('shows what will be decided, decides it and goes to the result', async () => {
    const { posts } = stub();
    const { container } = renderApp(PATH);
    await loaded();
    const main = screen.getByRole('main');
    expect(main).toHaveTextContent('not a State service');
    expect(main).toHaveTextContent(`Application number${APPLICATION_ID}`);
    expect(main).toHaveTextContent('Date of applicationNovember 4, 2026');
    expect(main).toHaveTextContent('Ana Prueba, born January 2, 1990 (applicant)');
    expect(main).toHaveTextContent('Luis Prueba, born March 4, 2015');
    expect(await axeViolations(container)).toEqual([]);

    await click('Decide now');
    expect(await screen.findByRole('heading', { level: 1, name: 'SNAP decision' })).toHaveFocus();
    expect(document.title).toBe('SNAP decision | RI Eligibility (open source)');
    expect(await screen.findByText('Eligible')).toBeInTheDocument();
    expect(posts()).toMatchObject([
      {
        url: `/api/v1${PATH}/determine`,
        headers: { Authorization: 'Bearer synthetic-access-token' },
        body: { leave_out_unverified: false },
      },
    ]);
  });

  it('leaves out what is not verified only when asked, and says when that is allowed', async () => {
    const { posts } = stub();
    renderApp(PATH);
    await loaded();
    const choice = screen.getByRole('checkbox', {
      name: 'Decide without what is not verified yet',
    });
    expect(choice).toHaveAccessibleDescription(/only if the household was told .* 273\.2\(f\)/);
    expect(choice).toHaveAccessibleDescription(
      /any disqualification .* until the 30 days are over/,
    );
    expect(screen.getByText(/^This leaves out whole records/)).toHaveTextContent(
      'take that answer back first',
    );
    await userEvent.click(choice);
    await click('Decide now');
    await waitFor(() => expect(posts()[0]?.body).toEqual({ leave_out_unverified: true }));
  });

  it('decides once, however often the button is pressed, and stays where the user goes', async () => {
    let answer: (value: unknown) => void = () => undefined;
    const { posts, reads } = stub(() => new Promise((resolve) => (answer = resolve)));
    renderApp(PATH);
    (await loaded()).focus();
    await userEvent.keyboard('{Enter}');
    expect(button('Deciding…')).toHaveFocus();
    expect(button('Deciding…')).toHaveAttribute('aria-disabled', 'true');
    await userEvent.keyboard('{Enter}');
    expect(posts()).toHaveLength(1);

    await userEvent.click(screen.getByRole('link', { name: 'System status' }));
    await act(async () => answer(await respond(201, APPROVED)));
    expect(screen.getByRole('heading', { level: 1, name: 'System status' })).toBeInTheDocument();
    expect(reads()).not.toContain(`/api/v1/determinations/${DECISION_ID}`);
  });

  const because = (type: string) => [{ type, loc: ['path', 'application_id'], msg: 'English' }];
  it.each([
    [409, because('parameters_not_reviewed'), 'Someone has to review the SNAP figures'],
    [409, because('rules_not_in_force'), 'no SNAP rules for the month of the application'],
    [409, because('person_merged'), 'was merged into another one'],
    [409, because('already_being_decided'), 'Someone else is deciding this application'],
    [409, because('a_later_reason'), 'The system did not accept this request.'],
    [409, 'in words', 'The system did not accept this request.'],
    [422, because('missing'), 'The system did not accept this request.'],
    [401, 'x', 'Your sign-in expired, so nothing was decided.'],
    [403, 'x', 'Your account is not allowed to decide this application.'],
    [503, 'x', 'We could not confirm that the decision was recorded.'],
  ])('explains a %i (%j) and lets the user try again', async (status, detail, message) => {
    stub(() => respond(status, { detail }));
    const { container } = renderApp(PATH);
    await loaded();
    await click('Decide now');
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    expect(await axeViolations(container)).toEqual([]);
    expect(button('Decide now')).not.toHaveAttribute('aria-disabled');
  });

  it('does not claim that nothing was decided when the connection fails', async () => {
    const answers = [() => Promise.reject(new TypeError('network down'))];
    stub(() => (answers.pop() ?? (() => respond(201, APPROVED)))());
    renderApp(PATH);
    await loaded();
    await click('Decide now');
    expect(await screen.findByRole('alert')).toHaveTextContent('We could not confirm');
    await click('Decide now');
    expect(await screen.findByText('Eligible')).toBeInTheDocument();
  });

  it('is fully in Spanish when Spanish is chosen', async () => {
    await i18n.changeLanguage('es');
    stub(() => respond(409, { detail: because('parameters_not_reviewed') }));
    const { container } = renderApp(PATH);
    await loaded();
    expect(screen.getByRole('main')).toHaveTextContent(
      'Ana Prueba, fecha de nacimiento: 2 de enero de 1990 (solicitante)',
    );
    await click('Decidir ahora');
    expect(await screen.findByRole('alert')).toHaveTextContent('No se decidió nada.');
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe('the deadlines of an application (#159)', () => {
  /** Waits for the clock to settle as well. */
  async function clockLoaded() {
    await loaded();
    const stillLoading = () =>
      screen.queryByText(/^(Loading the deadlines…|Cargando los plazos…)$/);
    if (stillLoading()) await waitForElementToBeRemoved(stillLoading);
    return screen.getByRole('region', { name: /^(Deadlines|Plazos)$/ });
  }

  it('shows how long it has waited, day 30 and day 60, and that the delay is ours', async () => {
    const { container } = (stub(), renderApp(PATH));
    const clock = await clockLoaded();
    expect(clock).toHaveTextContent('Waiting since filing16 days, as of November 20, 2026');
    expect(clock).toHaveTextContent('Decide by (day 30)December 4, 2026');
    expect(clock).toHaveTextContent('Day 60January 3, 2027');
    expect(clock).toHaveTextContent('Waiting onUs.');
    expect(clock).not.toHaveTextContent('Past');
    expect(within(clock).queryByRole('button')).toBeNull();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says when it can be denied, and offers nothing before then', async () => {
    stub(undefined, [], { ...OVERDUE_CLOCK, today: '2026-12-20', may_deny_from: '2027-01-04' });
    renderApp(PATH);
    const clock = await clockLoaded();
    expect(clock).toHaveTextContent('Waiting onThe household.');
    expect(clock).toHaveTextContent('can be denied for it from January 4, 2027, not before');
    expect(within(clock).queryByRole('button')).toBeNull();
  });

  it('lists what was asked for and is missing, and denies only once the worker confirms', async () => {
    const denied = { ...APPROVED, outcome: 'fail', reason_codes: ['SNAP-PROOF-NOT-GIVEN'] };
    const { posts } = stub(() => respond(201, denied), [], OVERDUE_CLOCK);
    const { container } = renderApp(PATH);
    const clock = await clockLoaded();
    expect(clock).toHaveTextContent('Decide by (day 30)December 4, 2026Past');
    expect(clock).toHaveTextContent(
      'Asked on December 1, 2026, due December 16, 2026:Ana Prueba: Income',
    );
    expect(clock).toHaveTextContent('Not given by the day it was dueAna Prueba: Income');
    expect(await axeViolations(container)).toEqual([]);

    await userEvent.click(within(clock).getByRole('button', { name: 'Deny for missing proof' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Check the box first');
    const box = screen.getByRole('checkbox', { name: /^I checked that the household/ });
    expect(box).toHaveFocus();
    expect(posts()).toEqual([]);

    await userEvent.click(box);
    await userEvent.click(within(clock).getByRole('button', { name: 'Deny for missing proof' }));
    expect(
      await screen.findByRole('heading', { level: 1, name: 'SNAP decision' }),
    ).toBeInTheDocument();
    expect(posts()).toMatchObject([{ url: `/api/v1${PATH}/deny-for-missing-proof`, body: {} }]);
  });

  it('says why nothing was decided when the API refuses', async () => {
    const refused = [{ type: 'waits_on_agency', loc: ['path', 'application_id'], msg: '' }];
    stub(() => respond(409, { detail: refused }), [], OVERDUE_CLOCK);
    renderApp(PATH);
    const clock = await clockLoaded();
    await userEvent.click(screen.getByRole('checkbox', { name: /^I checked that the household/ }));
    await userEvent.click(within(clock).getByRole('button', { name: 'Deny for missing proof' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('the delay is ours');
  });

  it('shows a missed interview, links to its notice, and denies for it once confirmed (#45)', async () => {
    const missed = { missed_on: '2026-11-10', contacted_on: null };
    const untold = { ...missed, notice_given_on: null, due_on: null, may_deny_from: null };
    stub(undefined, [], { ...CLOCK, missed_interview: untold });
    const first = renderApp(PATH);
    let clock = await clockLoaded();
    expect(clock).toHaveTextContent('Missed on November 10, 2026.');
    expect(
      within(clock).getByRole('link', { name: 'Give the notice of missed interview' }),
    ).toHaveAttribute('href', `${PATH}/missed-interview-notice`);
    expect(within(clock).queryByRole('button')).toBeNull();
    first.unmount();

    const denied = { ...APPROVED, outcome: 'fail', reason_codes: ['SNAP-INTERVIEW-MISSED'] };
    const told = {
      ...missed,
      notice_given_on: '2026-11-11',
      due_on: '2026-11-26',
      may_deny_from: '2027-01-04',
    };
    const household = {
      ...CLOCK,
      today: '2027-01-04',
      waiting_on: 'household',
      missed_interview: told,
    };
    const { posts } = stub(() => respond(201, denied), [], household);
    const { container } = renderApp(PATH);
    clock = await clockLoaded();
    expect(clock).toHaveTextContent('Waiting onThe household. It missed its interview');
    expect(clock).toHaveTextContent(
      'given the notice of missed interview on November 11, 2026, to get in touch by November 26, 2026',
    );
    expect(await axeViolations(container)).toEqual([]);
    const button = within(clock).getByRole('button', { name: 'Deny for the missed interview' });
    expect(within(clock).queryByRole('button', { name: 'Deny for missing proof' })).toBeNull();
    await userEvent.click(button);
    expect(await screen.findByRole('alert')).toHaveTextContent('Check the box first');
    await userEvent.click(screen.getByRole('checkbox', { name: /has not got in touch since/ }));
    await userEvent.click(button);
    expect(
      await screen.findByRole('heading', { level: 1, name: 'SNAP decision' }),
    ).toBeInTheDocument();
    expect(posts()).toMatchObject([{ url: `/api/v1${PATH}/deny-for-missed-interview`, body: {} }]);
  });

  it('says the second interview is ours once the household got in touch (#45)', async () => {
    const contacted = {
      missed_on: '2026-11-10',
      notice_given_on: '2026-11-11',
      contacted_on: '2026-11-12',
      due_on: '2026-11-26',
      may_deny_from: null,
    };
    stub(undefined, [], { ...CLOCK, missed_interview: contacted });
    renderApp(PATH);
    const clock = await clockLoaded();
    expect(clock).toHaveTextContent(
      'got in touch on November 12, 2026: schedule a second interview',
    );
    expect(within(clock).queryByRole('button')).toBeNull();
  });

  it('says that a decided application was decided, and offers no denial', async () => {
    stub(undefined, [], { ...OVERDUE_CLOCK, decided: true, waiting_on: null, may_deny_from: null });
    renderApp(PATH);
    const clock = await clockLoaded();
    expect(clock).toHaveTextContent('This application was decided.');
    expect(clock).not.toHaveTextContent('Past');
    expect(clock).not.toHaveTextContent('Waiting on');
    expect(within(clock).queryByRole('button')).toBeNull();
  });

  it('says when the figures for the deadlines are not reviewed', async () => {
    stubApi({
      permissions: WORKER,
      get: {
        [`/v1${PATH}`]: () => respond(200, APPLICATION),
        [`/v1${PATH}/determinations`]: () => respond(200, []),
        [`/v1${PATH}/clock`]: () =>
          respond(409, { detail: [{ type: 'parameters_not_reviewed', loc: [], msg: '' }] }),
      },
    });
    renderApp(PATH);
    await loaded();
    expect(await screen.findByText(/Someone has to review the SNAP figures/)).toBeInTheDocument();
  });

  it('is in Spanish when Spanish is chosen', async () => {
    await i18n.changeLanguage('es');
    stub(undefined, [], OVERDUE_CLOCK);
    renderApp(PATH);
    const clock = await clockLoaded();
    expect(clock).toHaveTextContent('Decidir a más tardar (día 30)4 de diciembre de 2026Vencido');
    expect(clock).toHaveTextContent('En espera deEl hogar.');
    expect(
      within(clock).getByRole('button', { name: 'Denegar por falta de comprobantes' }),
    ).toBeInTheDocument();
  });
});

describe('past decisions on an application', () => {
  it('lists decisions already made, newest first, linked to each', async () => {
    const older = {
      determination_id: DECISION_ID,
      created_at: '2026-11-04T10:00:00Z',
      outcome: 'fail' as const,
      demo: true,
    };
    const newer = {
      determination_id: '00000000-0000-4000-8000-000000000120',
      created_at: '2026-11-05T09:30:00Z',
      outcome: 'pass' as const,
      demo: true,
    };
    stub(undefined, [newer, older]);
    const { container } = renderApp(PATH);
    await loaded();
    const heading = await screen.findByRole('heading', {
      level: 2,
      name: 'Decisions on this application',
    });
    const list = heading.parentElement as HTMLElement;
    const links = within(list).getAllByRole('link');
    expect(links.map((l) => l.textContent)).toEqual([
      expect.stringContaining('Eligible'),
      expect.stringContaining('Not eligible'),
    ]);
    expect(links[0]).toHaveAttribute('href', `/determinations/${newer.determination_id}`);
    expect(links[1]).toHaveAttribute('href', `/determinations/${older.determination_id}`);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('marks only the decisions that were made in DEMO MODE', async () => {
    const made = (demo: boolean, created_at: string) => ({
      ...{ determination_id: demo ? DECISION_ID : '00000000-0000-4000-8000-000000000121' },
      ...{ created_at, outcome: 'pass' as const, demo },
    });
    stub(undefined, [made(true, '2026-11-05T09:30:00Z'), made(false, '2026-11-04T10:00:00Z')]);
    renderApp(PATH);
    await loaded();
    const heading = await screen.findByRole('heading', { name: 'Decisions on this application' });
    const rows = within(heading.parentElement as HTMLElement).getAllByRole('listitem');
    expect(rows.map((row) => row.textContent)).toEqual([
      expect.stringMatching(/^DEMO MODE Eligible, /),
      expect.stringMatching(/^Eligible, /),
    ]);
  });

  it('shows nothing when the application has no decisions yet', async () => {
    stub();
    renderApp(PATH);
    await loaded();
    expect(
      screen.queryByRole('heading', { name: 'Decisions on this application' }),
    ).not.toBeInTheDocument();
  });

  it('says when the decisions could not be loaded', async () => {
    stubApi({
      permissions: WORKER,
      get: {
        [`/v1${PATH}`]: () => respond(200, APPLICATION),
        [`/v1${PATH}/determinations`]: () => respond(500, {}),
      },
    });
    renderApp(PATH);
    await loaded();
    expect(await screen.findByText('The decisions could not be loaded.')).toBeInTheDocument();
  });
});

describe('deciding for a later month', () => {
  const past = (outcome: string) => [
    { determination_id: DECISION_ID, created_at: '2026-11-04T10:00:00Z', outcome, demo: true },
  ];
  const choice = () => screen.queryByLabelText('Decide for');

  it.each(['fail', 'unknown', 'pending_verification'])(
    'is not offered before an approval: %s',
    async (outcome) => {
      stub(undefined, past(outcome));
      renderApp(PATH);
      await loaded();
      expect(choice()).toBeNull();
    },
  );

  it('offers the next twelve months once approved, and sends the first day of one', async () => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date('2026-12-31T17:00:00Z') });
    const { posts } = stub(undefined, past('pass'));
    const { container } = renderApp(PATH);
    await loaded();
    const months = within(choice() as HTMLElement).getAllByRole<HTMLOptionElement>('option');
    expect(months).toHaveLength(13);
    expect(months[0]).toHaveTextContent('The month of application');
    const now = new Date();
    const next = new Date(now.getFullYear(), now.getMonth() + 1, 1);
    const value = `${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, '0')}-01`;
    expect(months[1]).toHaveValue(value);
    expect(months[1]).toHaveTextContent(
      next.toLocaleDateString('en', { month: 'long', year: 'numeric' }),
    );
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.selectOptions(choice() as HTMLElement, value);
    await click('Decide now');
    await waitFor(() =>
      expect(posts()[0]?.body).toEqual({ leave_out_unverified: false, month: value }),
    );
  });

  it.each([
    ['not_approved_yet', 'once the application is approved'],
    ['month_has_begun', 'That month has already begun'],
    ['later_month_decided', 'A later month was already decided'],
    ['period_over', 'The certification period ends before that month'],
    ['proof_first', 'Decide for the month of application again once the proof is in'],
  ])('explains why a month cannot be decided: %s', async (type, message) => {
    stub(() => respond(409, { detail: [{ type, loc: [], msg: 'English' }] }), past('pass'));
    renderApp(PATH);
    await loaded();
    await click('Decide now');
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
  });
});

describe('who may decide', () => {
  it('asks a signed-out visitor to sign in and brings them back', async () => {
    const { asked } = stub();
    const { manager } = renderApp(PATH, fakeManager());
    expect(await screen.findByText(/^Sign in to decide a SNAP application/)).toBeInTheDocument();
    await userEvent.click(
      within(screen.getByRole('main')).getByRole('button', { name: 'Sign in' }),
    );
    expect(manager.signinRedirect).toHaveBeenCalledWith(PATH);
    expect(asked()).toEqual(BEFORE_SIGN_IN);
  });

  it('reads nothing for someone who may not decide', async () => {
    const { reads } = stubApi({ permissions: ASSISTER });
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Your account cannot decide applications.',
    );
    expect(reads()).toEqual([]);
  });

  it.each([
    [404, 'There is no application with this number.'],
    [422, 'There is no application with this number.'],
    [500, 'The application could not be loaded.'],
  ])('explains a %i', async (status, message) => {
    stubApi({
      permissions: WORKER,
      get: { [`/v1${PATH}`]: () => respond(status, { detail: 'x' }) },
    });
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
  });
});

describe('opening an application by its number', () => {
  const EMPTY_LIST = { applications: [], page: 1, page_size: 25, total: 0 };
  const type = async (number: string) => {
    const input = await screen.findByLabelText('Application number');
    await userEvent.clear(input);
    await userEvent.type(input, number);
    await click('Open');
  };

  it('is linked in the navigation, and asks for the whole number', async () => {
    stubApi({
      permissions: WORKER,
      get: {
        [`/v1${PATH}`]: () => respond(200, APPLICATION),
        [`/v1${PATH}/determinations`]: () => respond(200, []),
        '/v1/snap/applications?page=1&page_size=25': () => respond(200, EMPTY_LIST),
      },
    });
    const { container } = renderApp('/');
    await userEvent.click(screen.getByRole('link', { name: 'Decide a SNAP application' }));
    await type(APPLICATION_ID.slice(0, 8));
    const input = screen.getByLabelText('Application number');
    expect(input).toHaveFocus();
    expect(input).toBeInvalid();
    expect(input).toHaveAccessibleDescription(/^The number shown after .* Enter the whole number/);
    expect(await axeViolations(container)).toEqual([]);
    await type(` ${APPLICATION_ID} `);
    expect(await loaded()).toBeInTheDocument();
  });

  it('is only for those who may read applications', async () => {
    stubApi({ permissions: ['profile:read'] });
    renderApp('/snap/applications');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Your account cannot read applications.',
    );
    expect(screen.queryByLabelText('Application number')).not.toBeInTheDocument();
  });

  it('is offered to assisters too, who cannot decide but may find an application', async () => {
    stubApi({
      permissions: ASSISTER,
      get: { '/v1/snap/applications?page=1&page_size=25': () => respond(200, EMPTY_LIST) },
    });
    renderApp('/snap/applications');
    expect(await screen.findByLabelText('Application number')).toBeInTheDocument();
  });

  it.each([
    [WORKER, 1],
    [ASSISTER, 0],
  ])('is offered after submitting an application with %j: %i', async (permissions, links) => {
    stubApi({ permissions });
    renderForm();
    await fillToReview();
    await click('Submit application');
    await screen.findByRole('heading', { name: 'Application recorded' });
    const link = screen.queryAllByRole('link', { name: 'Decide this application' });
    expect(link).toHaveLength(links);
    link.forEach((l) => expect(l).toHaveAttribute('href', PATH));
  });
});
