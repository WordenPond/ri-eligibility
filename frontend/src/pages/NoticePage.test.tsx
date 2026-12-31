import { act, cleanup, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import { todayInRhodeIsland } from '../lib/format';
import { DECISION_ID, notice } from '../test/decisions';
import { ASSISTER, renderApp, respond, stubApi, WORKER } from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';

const DECISION = `/determinations/${DECISION_ID}`;
const PATH = `${DECISION}/notice`;

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

const GIVEN = `/v1${DECISION}/notice/given`;

const stub = (answer?: () => Promise<unknown>) =>
  stubApi({
    permissions: WORKER,
    get: {
      ...Object.fromEntries(
        ['en', 'es'].map((language) => [
          `/v1${PATH}?language=${language}`,
          answer ?? (() => respond(200, notice(language))),
        ]),
      ),
      [GIVEN]: () => respond(200, []),
    },
  });

const noticePaths = () =>
  Object.fromEntries(
    ['en', 'es'].map((language) => [
      `/v1${PATH}?language=${language}`,
      () => respond(200, notice(language)),
    ]),
  );

const delivery = (method: string) => ({
  id: 'g1',
  determination_id: DECISION_ID,
  language: 'en',
  wording_version: 1,
  kind: 'approval',
  method,
  given_on: '2026-12-13',
  recorded_at: '2026-12-13T15:18:00Z',
  recorded_by: 'worker-0001',
});

describe('the notice', () => {
  it('shows all of it, first of all that it is not official', async () => {
    stub();
    const { container } = renderApp(PATH);
    const article = await screen.findByRole('article');
    expect(article).toHaveTextContent(/^Not official \(en\)Not reviewed \(en\)December 13, 2026/);
    expect(within(article).getByRole('heading', { level: 2 })).toHaveTextContent(/^Title \(en\)$/);
    for (const text of [
      'Amounts (en)A passage with lines',
      'Each month$668',
      'A passage with items',
      'Luis Prueba',
      'SNAP office: 401-555-0100',
      'Free legal help: Example Legal Aid (fictional), 401-555-0101',
    ])
      expect(article).toHaveTextContent(text);
    expect(screen.getByRole('link', { name: 'Back to the decision' })).toHaveAttribute(
      'href',
      DECISION,
    );
    expect(await axeViolations(container)).toEqual([]);
  });

  it('starts in the language of the page, and can be read in the other one', async () => {
    await i18n.changeLanguage('es');
    const { reads } = stub();
    const { container } = renderApp(PATH);
    expect(await screen.findByText('Title (es)')).toBeInTheDocument();
    expect(screen.getByText('13 de diciembre de 2026')).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText('Idioma del aviso'), 'en');
    const article = (await screen.findByText('Title (en)')).closest('article');
    expect(article).toHaveAttribute('lang', 'en');
    expect(article).toHaveTextContent('December 13, 2026');
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Aviso para el hogar');
    const noticeReads = reads().filter((url) => url.includes('?language='));
    expect(noticeReads).toEqual(
      ['es', 'en'].map((language) => `/api/v1${PATH}?language=${language}`),
    );
    expect(reads().filter((url) => url.endsWith('/notice/given'))).toHaveLength(1);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('marks the notice of a demo in the language of the notice', async () => {
    stubApi({
      demo: true,
      permissions: WORKER,
      get: {
        ...Object.fromEntries(
          ['en', 'es'].map((language) => [
            `/v1${PATH}?language=${language}`,
            () => respond(200, notice(language, true)),
          ]),
        ),
        [GIVEN]: () => respond(200, []),
      },
    });
    const { container } = renderApp(PATH);
    const title = () => within(screen.getByRole('article')).getByRole('heading', { level: 2 });
    await screen.findByRole('article');
    expect(title()).toHaveTextContent('DEMO MODE Title (en)');
    await userEvent.selectOptions(screen.getByLabelText('Language of the notice'), 'es');
    await screen.findByText('Title (es)');
    expect(title()).toHaveTextContent('MODO DEMO Title (es)');
    expect(screen.getByRole('complementary')).toHaveTextContent(/^DEMO MODE\./);
    expect(await axeViolations(container)).toEqual([]);
  });

  it.each([
    ['not_decided', 'because the application is not decided'],
    ['same_as_before', 'already made the same change'],
    ['period_over', 'The household has to apply again.'],
    ['name_missing', 'had no name on record'],
    ['parameters_not_reviewed', 'nobody had reviewed one of the figures'],
    ['parameters_missing', 'was not on record'],
    ['would_end_coverage', 'would end or reduce coverage'],
    ['not_a_snap_decision', 'There is no notice of this decision.'],
  ])('explains why there is none: %s', async (type, message) => {
    stub(() => respond(409, { detail: [{ type, loc: [], msg: 'English' }] }));
    const { container } = renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    expect(await axeViolations(container)).toEqual([]);
  });

  it.each([
    ['an unknown number', () => respond(404, {}), 'There is no decision with this number.'],
    ['a malformed number', () => respond(422, {}), 'There is no decision with this number.'],
    ['a server error', () => respond(500, {}), 'The notice could not be loaded.'],
    ['no answer', () => Promise.reject(new TypeError('x')), 'The notice could not be loaded.'],
  ])('explains %s', async (_, answer, message) => {
    stub(answer);
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
  });

  it('is only for those who may see decisions', async () => {
    const { reads } = stubApi({ permissions: ASSISTER });
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent('Your account cannot see decisions');
    expect(reads()).toEqual([]);
  });

  it('is gone once the session ends', async () => {
    stub();
    const { manager } = renderApp(PATH);
    await screen.findByRole('article');
    act(() => manager.emitUnloaded());
    await waitFor(() => expect(screen.queryByRole('article')).not.toBeInTheDocument());
    expect(screen.getByRole('main')).not.toHaveTextContent('Prueba');
  });
});

describe('recording that the notice was given', () => {
  it('records it as given, then lists it', async () => {
    const given: unknown[] = [];
    stubApi({
      permissions: WORKER,
      post: () => {
        given.push(delivery('in_person'));
        return respond(201, delivery('in_person'));
      },
      get: { ...noticePaths(), [GIVEN]: () => respond(200, [...given]) },
    });
    renderApp(PATH);
    await screen.findByRole('article');
    expect(screen.getByText('Not yet recorded as given.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Record as given' }));
    expect(await screen.findByText('By hand — December 13, 2026 (English)')).toBeInTheDocument();
    expect(screen.queryByText('Not yet recorded as given.')).toBeNull();
  });

  it('sends the method and the language on screen', async () => {
    const { posts } = stubApi({
      permissions: WORKER,
      post: () => respond(201, delivery('by_mail')),
      get: { ...noticePaths(), [GIVEN]: () => respond(200, []) },
    });
    renderApp(PATH);
    await screen.findByRole('article');
    await userEvent.selectOptions(screen.getByLabelText('How it was given'), 'by_mail');
    await userEvent.click(screen.getByRole('button', { name: 'Record as given' }));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]).toMatchObject({
      url: `/api${GIVEN}`,
      body: { language: 'en', method: 'by_mail', given_on: todayInRhodeIsland() },
    });
    expect(await screen.findByRole('status')).toHaveTextContent('Recorded as given on');
  });

  it('records the day a notice was mailed, which can be before today, never after', async () => {
    const { posts } = stubApi({
      permissions: WORKER,
      post: () => respond(201, delivery('by_mail')),
      get: { ...noticePaths(), [GIVEN]: () => respond(200, []) },
    });
    renderApp(PATH);
    await screen.findByRole('article');
    const day = screen.getByLabelText('Day it was given');
    expect(day).toHaveValue(todayInRhodeIsland());
    await userEvent.clear(day);
    await userEvent.type(day, '2999-01-01');
    await userEvent.click(screen.getByRole('button', { name: 'Record as given' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('today or earlier');
    expect(posts()).toHaveLength(0);
    await userEvent.clear(day);
    await userEvent.type(day, '2026-01-05');
    await userEvent.click(screen.getByRole('button', { name: 'Record as given' }));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]?.body).toMatchObject({ given_on: '2026-01-05' });
    expect(await screen.findByRole('status')).toHaveTextContent('January 5, 2026');
  });

  it.each([
    [401, '', 'Your session has ended'],
    [403, '', 'do not have permission'],
    [409, 'not_decided', 'no notice to record'],
    [409, 'decided_again', 'the notice of the latest decision'],
    [409, 'already_being_decided', 'deciding this application right now'],
    [422, 'invalid_date', 'too late to give this notice'],
    [500, '', 'could not be recorded'],
  ])('explains a %i %s when recording fails', async (status, type, message) => {
    stubApi({
      permissions: WORKER,
      post: () => respond(status, { detail: type ? [{ type, loc: [], msg: 'English' }] : [] }),
      get: { ...noticePaths(), [GIVEN]: () => respond(200, []) },
    });
    renderApp(PATH);
    await screen.findByRole('article');
    await userEvent.click(screen.getByRole('button', { name: 'Record as given' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(message);
  });

  it('explains that nothing answered', async () => {
    stubApi({
      permissions: WORKER,
      post: () => Promise.reject(new TypeError('x')),
      get: { ...noticePaths(), [GIVEN]: () => respond(200, []) },
    });
    renderApp(PATH);
    await screen.findByRole('article');
    await userEvent.click(screen.getByRole('button', { name: 'Record as given' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('could not be recorded');
  });

  it.each([
    ['reduction', 'Then they go down on January 1, 2027.'],
    ['termination', 'there are none from January 1, 2027 on.'],
  ])('says that a %s waits until the household was told', async (kind, message) => {
    const given: unknown[] = [];
    const changed = { ...notice('en'), kind, effective_on: '2027-01-01', waits: true };
    stubApi({
      permissions: WORKER,
      post: () => {
        given.push(delivery('in_person'));
        return respond(201, delivery('in_person'));
      },
      get: {
        [`/v1${PATH}?language=en`]: () => respond(200, changed),
        [GIVEN]: () => respond(200, [...given]),
      },
    });
    const { container } = renderApp(PATH);
    expect(await screen.findByText(new RegExp(message))).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.click(screen.getByRole('button', { name: 'Record as given' }));
    await waitFor(() => expect(screen.queryByText(new RegExp(message))).toBeNull());
  });

  it.each(['change', 'termination'])('does not say so of a %s that does not wait', async (kind) => {
    const changed = { ...notice('en'), kind, effective_on: '2027-01-01' };
    stubApi({
      permissions: WORKER,
      get: {
        [`/v1${PATH}?language=en`]: () => respond(200, changed),
        [GIVEN]: () => respond(200, []),
      },
    });
    renderApp(PATH);
    await screen.findByText('Not yet recorded as given.');
    expect(screen.queryByText(/until you record here/)).toBeNull();
  });

  it('does not offer recording to someone who may only read', async () => {
    stubApi({
      permissions: ['determination:read'],
      get: { ...noticePaths(), [GIVEN]: () => respond(200, []) },
    });
    renderApp(PATH);
    await screen.findByRole('article');
    expect(screen.queryByRole('button', { name: 'Record as given' })).toBeNull();
    expect(screen.getByText('Not yet recorded as given.')).toBeInTheDocument();
  });
});

describe('the notice that a SNAP certification period ends (#45)', () => {
  const APPLICATION = '00000000-0000-4000-8000-000000001101';
  const EXPIRATION = `/snap/applications/${APPLICATION}/expiration-notice`;
  const expirationPaths = (given: () => Promise<unknown>) => ({
    ...Object.fromEntries(
      ['en', 'es'].map((language) => [
        `/v1${EXPIRATION}?language=${language}`,
        () => respond(200, { ...notice(language), kind: 'expiration' }),
      ]),
    ),
    [`/v1${EXPIRATION}/given`]: given,
  });

  it('is read and recorded as the application’s, back to the application', async () => {
    const { posts } = stubApi({
      permissions: WORKER,
      post: () => respond(201, { ...delivery('by_mail'), kind: 'expiration' }),
      get: expirationPaths(() => respond(200, [])),
    });
    const { container } = renderApp(EXPIRATION);
    await screen.findByRole('article');
    expect(
      screen.getByRole('heading', { name: 'Notice that the certification period ends' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Back to the application' })).toHaveAttribute(
      'href',
      `/snap/applications/${APPLICATION}`,
    );
    await userEvent.selectOptions(screen.getByLabelText('How it was given'), 'by_mail');
    await userEvent.click(screen.getByRole('button', { name: 'Record as given' }));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]).toMatchObject({
      url: `/api/v1${EXPIRATION}/given`,
      body: { language: 'en', method: 'by_mail' },
    });
    expect(await axeViolations(container)).toEqual([]);
  });

  it('explains that it is given only in its window', async () => {
    stubApi({
      permissions: WORKER,
      post: () => respond(422, { detail: [{ type: 'invalid_date', loc: [], msg: 'English' }] }),
      get: expirationPaths(() => respond(200, [])),
    });
    renderApp(EXPIRATION);
    await screen.findByRole('article');
    await userEvent.click(screen.getByRole('button', { name: 'Record as given' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'only in the month before the last month',
    );
  });
});

describe('the notice of missed interview (#45)', () => {
  const APPLICATION = '00000000-0000-4000-8000-000000001102';
  const MISSED = `/snap/applications/${APPLICATION}/missed-interview-notice`;
  const missedPaths = (given: () => Promise<unknown>) => ({
    ...Object.fromEntries(
      ['en', 'es'].map((language) => [
        `/v1${MISSED}?language=${language}`,
        () => respond(200, { ...notice(language), kind: 'missed_interview' }),
      ]),
    ),
    [`/v1${MISSED}/given`]: given,
  });

  it('is read and recorded as the application’s, back to the application', async () => {
    const { posts } = stubApi({
      permissions: WORKER,
      post: () => respond(201, { ...delivery('by_mail'), kind: 'missed_interview' }),
      get: missedPaths(() => respond(200, [])),
    });
    const { container } = renderApp(MISSED);
    await screen.findByRole('article');
    expect(screen.getByRole('heading', { name: 'Notice of missed interview' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Back to the application' })).toHaveAttribute(
      'href',
      `/snap/applications/${APPLICATION}`,
    );
    await userEvent.selectOptions(screen.getByLabelText('How it was given'), 'by_mail');
    await userEvent.click(screen.getByRole('button', { name: 'Record as given' }));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]).toMatchObject({
      url: `/api/v1${MISSED}/given`,
      body: { language: 'en', method: 'by_mail' },
    });
    expect(await axeViolations(container)).toEqual([]);
  });

  it('explains that it is given on or after the interview missed', async () => {
    stubApi({
      permissions: WORKER,
      post: () => respond(422, { detail: [{ type: 'invalid_date', loc: [], msg: 'English' }] }),
      get: missedPaths(() => respond(200, [])),
    });
    renderApp(MISSED);
    await screen.findByRole('article');
    await userEvent.click(screen.getByRole('button', { name: 'Record as given' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'on or after the day of the interview',
    );
  });
});

describe('copies for authorized representatives (#42)', () => {
  const REP = '00000000-0000-4000-8000-000000000421';
  const copies = [
    { representative: REP, name: 'Rowan Example', organization: 'Synthetic Legal Aid' },
  ];
  const waiting = (language: string, addressee = 'Ana Prueba') => ({
    ...notice(language),
    kind: 'termination' as const,
    waits: true,
    effective_on: '2027-01-01',
    addressee,
    copies,
  });

  it('shows whose copy is on screen, what is still owed, and records a copy as given', async () => {
    const { posts } = stubApi({
      permissions: WORKER,
      post: () => respond(201, { ...delivery('by_mail'), representative: REP }),
      get: {
        [`/v1${PATH}?language=en`]: () => respond(200, waiting('en')),
        [`/v1${PATH}?language=en&representative=${REP}`]: () =>
          respond(200, waiting('en', 'Rowan Example, Synthetic Legal Aid')),
        [GIVEN]: () => respond(200, [delivery('in_person')]),
      },
    });
    const { container } = renderApp(PATH);
    await screen.findByRole('article');
    expect(
      screen.getByText('An authorized representative gets a copy of this notice.'),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        /A change waits until each of them .*: Rowan Example, Synthetic Legal Aid\./,
      ),
    ).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText('Whose notice to show'), REP);
    expect(
      await screen.findByText('Rowan Example, Synthetic Legal Aid', { selector: 'article p' }),
    ).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.click(screen.getByRole('button', { name: 'Record this copy as given' }));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]?.body).toEqual({
      language: 'en',
      method: 'in_person',
      given_on: todayInRhodeIsland(),
      representative: REP,
    });
  });

  it('lists a copy given, by whom it was for', async () => {
    stubApi({
      permissions: WORKER,
      get: {
        [`/v1${PATH}?language=en`]: () => respond(200, waiting('en')),
        [GIVEN]: () =>
          respond(200, [
            delivery('by_mail'),
            { ...delivery('by_mail'), id: 'g2', representative: REP },
            { ...delivery('by_mail'), id: 'g3', representative: 'someone-no-longer-listed' },
          ]),
      },
    });
    renderApp(PATH);
    expect(await screen.findByText(/— copy for Rowan Example/)).toBeInTheDocument();
    expect(screen.getByText(/— copy for a representative/)).toBeInTheDocument();
    // Every copy was given: nothing more is owed.
    expect(screen.queryByText(/A change waits until each of them/)).toBeNull();
  });

  it('says when nobody gets that copy', async () => {
    stubApi({
      permissions: WORKER,
      get: {
        [`/v1${PATH}?language=en`]: () =>
          respond(409, { detail: [{ type: 'not_a_representative', loc: [], msg: 'x' }] }),
        [GIVEN]: () => respond(200, []),
      },
    });
    renderApp(PATH);
    expect(await screen.findByText(/Nobody with this designation gets a copy/)).toBeInTheDocument();
  });
});

describe('the reminder letter of migrant and seasonal farmworkers (#45)', () => {
  const APPLICATION = '00000000-0000-4000-8000-000000001103';
  const REMINDER = `/snap/applications/${APPLICATION}/migrant-reminder`;
  const reminderPaths = (given: () => Promise<unknown>) => ({
    ...Object.fromEntries(
      ['en', 'es'].map((language) => [
        `/v1${REMINDER}?language=${language}`,
        () => respond(200, { ...notice(language), kind: 'migrant_reminder' }),
      ]),
    ),
    [`/v1${REMINDER}/given`]: given,
  });

  it('is read and recorded as the application’s, back to the application', async () => {
    const { posts } = stubApi({
      permissions: WORKER,
      post: () => respond(201, { ...delivery('by_mail'), kind: 'migrant_reminder' }),
      get: reminderPaths(() => respond(200, [])),
    });
    const { container } = renderApp(REMINDER);
    await screen.findByRole('article');
    expect(
      screen.getByRole('heading', { name: 'Reminder letter to report changes' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Back to the application' })).toHaveAttribute(
      'href',
      `/snap/applications/${APPLICATION}`,
    );
    await userEvent.selectOptions(screen.getByLabelText('How it was given'), 'by_mail');
    await userEvent.click(screen.getByRole('button', { name: 'Record as given' }));
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]).toMatchObject({
      url: `/api/v1${REMINDER}/given`,
      body: { language: 'en', method: 'by_mail' },
    });
    expect(await axeViolations(container)).toEqual([]);
  });

  it('explains that it is given only in the 12th month', async () => {
    stubApi({
      permissions: WORKER,
      post: () => respond(422, { detail: [{ type: 'invalid_date', loc: [], msg: 'English' }] }),
      get: reminderPaths(() => respond(200, [])),
    });
    renderApp(REMINDER);
    await screen.findByRole('article');
    await userEvent.click(screen.getByRole('button', { name: 'Record as given' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'only in the 12th month of the certification period',
    );
  });
});
