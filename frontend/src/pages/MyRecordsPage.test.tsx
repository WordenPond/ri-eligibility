/** My records (#20): a signed-in person connects their records with a worker's code. Synthetic
 * people only. */
import { cleanup, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { MyNotice, MyPerson } from '../lib/accountLinks';
import type { Case } from '../lib/people';
import { notice, uuid } from '../test/decisions';
import { renderApp, respond, stubApi } from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';

silentConsole();
afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

const APPLICANT = ['profile:read', 'own_record:read', 'own_record:link'];
const ANA = uuid(851);
const LUIS = uuid(852);
const ME: MyPerson = { person_id: ANA, kind: 'self', given_name: 'Ana', family_name: 'Prueba' };
const THEM: MyPerson = { ...ME, person_id: LUIS, kind: 'representative', given_name: 'Luis' };
const CASE: Case = {
  person_id: ANA,
  given_name: 'Ana',
  family_name: 'Prueba',
  applications: [
    {
      application_id: uuid(861),
      program: 'snap',
      kind: 'snap',
      application_date: '2026-11-04',
      status: 'submitted',
      applicant: true,
    },
  ],
  coverage: [
    {
      program: 'snap',
      eligibility_group: null,
      start: '2026-11-01',
      end: null,
      determination_id: uuid(871),
      ended_by_determination_id: null,
      goes_on: false,
    },
    {
      program: 'medicaid',
      eligibility_group: null,
      start: '2026-01-01',
      end: '2026-07-01',
      determination_id: uuid(872),
      ended_by_determination_id: null,
      goes_on: true,
    },
  ],
  determinations: [
    {
      determination_id: uuid(871),
      application_id: uuid(861),
      program: 'snap',
      rule_id: 'snap.eligibility',
      month: '2026-11-01',
      created_at: '2026-11-20T15:00:00Z',
      outcome: 'pass',
      demo: true,
      about_them: true,
    },
  ],
};

const GIVEN: MyNotice = {
  notice_id: uuid(881),
  determination_id: uuid(871),
  program: 'snap',
  kind: 'approval',
  language: 'es',
  method: 'by_mail',
  given_on: '2026-11-21',
  effective_on: null,
  copy_for_representative: false,
  demo: true,
};
const COPY: MyNotice = { ...GIVEN, notice_id: uuid(882), copy_for_representative: true };
const NOTICES = [COPY, GIVEN];

function show(
  path = '/my-records',
  people: MyPerson[][] = [[]],
  post: () => Promise<unknown> = () => respond(404, { detail: 'code_not_usable' }),
  permissions = APPLICANT,
  extra: Record<string, () => Promise<unknown>> = {},
) {
  const answers = [...people];
  const tools = stubApi({
    permissions,
    post,
    get: {
      '/v1/me/people': () =>
        respond(200, { people: answers.length > 1 ? answers.shift() : answers[0] }),
      [`/v1/me/people/${ANA}`]: () => respond(200, CASE),
      [`/v1/me/people/${LUIS}`]: () => respond(404, {}),
      [`/v1/me/people/${ANA}/notices`]: () => respond(200, { notices: NOTICES }),
      ...extra,
    },
  });
  return { ...tools, ...renderApp(path) };
}

const field = () => screen.getByRole('textbox', { name: 'Code from your worker' });
const connect = () => userEvent.click(screen.getByRole('button', { name: 'Connect my records' }));

describe('my records', () => {
  it('connects them with the code a worker gave', async () => {
    const { posts, container } = show('/my-records', [[], [ME]], () => respond(201, ME));
    expect(
      await screen.findByText(/^Your sign-in is not connected to any records yet/),
    ).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
    await connect();
    expect(screen.getByRole('alert')).toHaveTextContent('Type the code your worker gave you.');
    expect(posts()).toEqual([]);
    await userEvent.type(field(), 'abcd efgh jkmn');
    await connect();
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Done. Your records are connected.',
    );
    expect(posts()[0]).toMatchObject({
      url: '/api/v1/me/account-links',
      body: { code: 'abcd efgh jkmn' },
    });
    expect(field()).toHaveValue('');
    expect(await screen.findByRole('link', { name: 'Ana Prueba' })).toHaveAttribute(
      'href',
      `/my-records/${ANA}`,
    );
  });

  it('says why a code did not connect anything', async () => {
    const replies = [
      () => respond(404, { detail: 'code_not_usable' }),
      // Longer than any code: refused by its shape, and just as unusable.
      () => respond(422, { detail: [{ type: 'string_too_long', loc: ['body', 'code'] }] }),
      () => respond(429, { detail: 'too_many_tries' }),
      () => respond(500, {}),
      () => respond(201, THEM),
    ];
    show('/my-records', [[]], () => (replies.shift() ?? (() => respond(500, {})))());
    await screen.findByText(/^Your sign-in is not connected/);
    await userEvent.type(field(), 'WRONG');
    for (const said of [
      /^That code can’t be used\. It may have a typo/,
      /^That code can’t be used\. It may have a typo/,
      /^Too many codes were tried today/,
      /^Something went wrong and nothing changed/,
    ]) {
      await connect();
      expect(await screen.findByRole('alert')).toHaveTextContent(said);
    }
    await connect();
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Done. The records of the person you act for are connected.',
    );
  });

  it('shows the coverage, applications and decisions of someone they may see', async () => {
    const { container } = show(`/my-records/${ANA}`, [[ME, THEM]]);
    expect(
      await screen.findByRole('heading', { level: 2, name: 'Records of Ana Prueba' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Ana Prueba' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    expect(screen.getByText(/\(you\)$/)).toBeInTheDocument();
    expect(screen.getByText(/\(you act for them\)$/)).toBeInTheDocument();
    expect(screen.getByText(/^SNAP: from November 1, 2026/)).toBeInTheDocument();
    // Coverage whose period is over goes on while its renewal is not decided.
    expect(
      screen.getByText(
        /The period ended on June 30, 2026, and the coverage goes on until its renewal is decided\./,
      ),
    ).toBeInTheDocument();
    expect(screen.getByText('SNAP, applied November 4, 2026 (The applicant)')).toBeInTheDocument();
    expect(screen.getByText(/^SNAP, November 2026: /)).toBeInTheDocument();
    // Nothing here leads to a worker's page.
    expect(screen.queryByRole('link', { name: /decision/i })).toBeNull();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says when the records are not theirs, or could not be loaded', async () => {
    show(`/my-records/${LUIS}`, [[ME]]);
    expect(await screen.findByText('These records are not available to you.')).toBeInTheDocument();
    cleanup();
    stubApi({ permissions: APPLICANT, get: { '/v1/me/people': () => respond(500, {}) } });
    renderApp('/my-records');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Your records could not be loaded. Try again later.',
    );
  });

  it('is for people who applied and their representatives', async () => {
    show('/my-records', [[]], undefined, ['profile:read', 'person:read']);
    expect(
      await screen.findByText('This page is for people who applied and their representatives.'),
    ).toBeInTheDocument();
    cleanup();
    show('/my-records', [[]], undefined, ['profile:read', 'own_record:read']);
    await screen.findByText(/^Your sign-in is not connected/);
    expect(screen.queryByRole('textbox')).toBeNull();
  });

  it('is in Spanish too', async () => {
    await i18n.changeLanguage('es');
    show();
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent('Mis registros');
    expect(
      await screen.findByRole('textbox', { name: 'Código de su trabajador' }),
    ).toBeInTheDocument();
  });
});

describe('their notices', () => {
  const reading = `/v1/me/people/${ANA}/notices/${GIVEN.notice_id}`;

  it('lists those given, and nothing before', async () => {
    const { container } = show(`/my-records/${ANA}`, [[ME]]);
    expect(await screen.findByRole('heading', { level: 3, name: 'Notices' })).toBeInTheDocument();
    const items = screen.getAllByText(/^Approval about SNAP, given November 21, 2026/);
    expect(items).toHaveLength(2);
    expect(screen.getByText(/the copy for the representative/)).toBeInTheDocument();
    const links = screen.getAllByRole('link', { name: 'Read it' });
    expect(links.map((a) => a.getAttribute('href'))).toEqual([
      `/my-records/${ANA}/notices/${COPY.notice_id}`,
      `/my-records/${ANA}/notices/${GIVEN.notice_id}`,
    ]);
    // A decision in DEMO MODE says so wherever it shows.
    // One decision and both notices were decided in DEMO MODE.
    expect(screen.getAllByText('DEMO MODE')).toHaveLength(3);
    expect(await axeViolations(container)).toEqual([]);
    cleanup();
    show(`/my-records/${ANA}`, [[ME]], undefined, APPLICANT, {
      [`/v1/me/people/${ANA}/notices`]: () => respond(200, { notices: [] }),
    });
    expect(await screen.findByText(/^No notices were given yet\./)).toBeInTheDocument();
  });

  it('shows one as it was given: its words, in its language', async () => {
    const { container } = show(
      `/my-records/${ANA}/notices/${GIVEN.notice_id}`,
      [[ME]],
      undefined,
      APPLICANT,
      {
        [reading]: () => respond(200, { given: GIVEN, notice: notice('es', true) }),
      },
    );
    expect(await screen.findByText('Given November 21, 2026, By mail.')).toBeInTheDocument();
    const article = screen.getByRole('article');
    expect(article).toHaveAttribute('lang', 'es');
    expect(article).toHaveTextContent('Title (es)');
    expect(article).toHaveTextContent('Not official (es)');
    expect(screen.getByRole('link', { name: 'Back to the records' })).toHaveAttribute(
      'href',
      `/my-records/${ANA}`,
    );
    expect(await axeViolations(container)).toEqual([]);
  });

  it.each([
    [409, 'This notice can’t be shown here exactly as it was given. Ask your worker for a copy.'],
    [404, 'This notice is not available to you.'],
    [422, 'This notice is not available to you.'],
    [500, 'This notice could not be loaded. Try again later.'],
  ])('says why one can’t be shown (%i)', async (status, said) => {
    show(`/my-records/${ANA}/notices/${GIVEN.notice_id}`, [[ME]], undefined, APPLICANT, {
      [reading]: () => respond(status, {}),
    });
    expect(await screen.findByRole('alert')).toHaveTextContent(said);
  });

  it('is for people who applied and their representatives', async () => {
    show(`/my-records/${ANA}/notices/${GIVEN.notice_id}`, [[]], undefined, [
      'profile:read',
      'person:read',
    ]);
    expect(
      await screen.findByText('This page is for people who applied and their representatives.'),
    ).toBeInTheDocument();
  });

  it('is in Spanish too', async () => {
    await i18n.changeLanguage('es');
    show(`/my-records/${ANA}`, [[ME]]);
    expect(await screen.findByRole('heading', { level: 3, name: 'Avisos' })).toBeInTheDocument();
    expect(
      screen.getAllByText(/^Aprobación sobre SNAP, entregado el 21 de noviembre de 2026/),
    ).toHaveLength(2);
  });
});
