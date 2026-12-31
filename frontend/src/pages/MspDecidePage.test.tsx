/** Deciding a month of a Medicare Savings Program application (#48). */
import { cleanup, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import { monthsAround, type SsiApplication, type SsiDecided } from '../lib/ssiApplications';
import { renderApp, respond, stubApi, WORKER } from '../test/intake';
import {
  COUPLE,
  decisionSummary,
  MSP_APPLICATION,
  MSP_APPLICATION_ID,
  MSP_APPROVED,
  MSP_DEMO,
  MSP_DENIED,
  ROSA,
  TOMAS,
  TOMAS_DECISION,
} from '../test/ssi';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';

const PATH = `/msp/applications/${MSP_APPLICATION_ID}`;
const API = `/v1${PATH}`;

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

const DECIDED: SsiDecided = {
  determinations: [MSP_APPROVED, { ...MSP_DENIED, determination_id: TOMAS_DECISION }],
  granted: [
    {
      person_id: ROSA,
      determination_id: MSP_APPROVED.determination_id,
      eligibility_group: 'qmb',
      start: '2026-12-01',
      end: '2027-12-01',
    },
  ],
};

interface Stub {
  application?: SsiApplication;
  post?: () => Promise<unknown>;
  /** The decisions listed before, and after, a decision is made here. */
  past?: unknown[];
  after?: unknown[];
  permissions?: string[];
}

function stub({
  application = MSP_APPLICATION,
  post = () => respond(201, DECIDED),
  past = [],
  after = past,
  permissions = WORKER,
}: Stub = {}) {
  let decided = false;
  return stubApi({
    permissions,
    post: () => {
      decided = true;
      return post();
    },
    get: {
      [API]: () => respond(200, application),
      [`${API}/determinations`]: () => respond(200, decided ? after : past),
    },
  });
}

/** Waits for the page, with the decisions already made, to have loaded. */
async function shown(text: string) {
  await screen.findByText(text);
  await waitFor(() => expect(screen.queryByText(/Loading the decisions|Cargando/)).toBeNull());
}

const decide = () => userEvent.click(screen.getByRole('button', { name: 'Decide now' }));

describe('deciding a Medicare Savings Program application', () => {
  it('shows who is on it and who applies', async () => {
    stub();
    const { container } = renderApp(PATH);
    await shown('Rosa Prueba (applicant)');
    expect(screen.getByText(/^Tomás Prueba, spouse at home, not applying/)).toBeInTheDocument();
    expect(screen.getByText('November 4, 2026')).toBeInTheDocument();
    expect(screen.getByLabelText('Decide for')).toHaveDisplayValue(
      'The month of application (November 2026)',
    );
    expect(await axeViolations(container)).toEqual([]);
  });

  it('decides the month of application, and shows each result and what it granted', async () => {
    const after = [
      decisionSummary(MSP_APPROVED, ROSA),
      decisionSummary({ ...MSP_DENIED, determination_id: TOMAS_DECISION }, TOMAS),
    ];
    const { posts, reads } = stub({ application: COUPLE, after });
    const { container } = renderApp(PATH);
    await shown('Tomás Prueba, spouse, also applying');
    await decide();
    const done = await screen.findByRole('heading', { level: 2, name: 'Just decided' });
    expect(done).toHaveFocus();
    const section = done.parentElement as HTMLElement;
    expect(
      within(section).getByRole('link', { name: 'Rosa Prueba, December 2026: Eligible' }),
    ).toHaveAttribute('href', `/determinations/${MSP_APPROVED.determination_id}`);
    expect(
      within(section).getByRole('link', { name: 'Tomás Prueba, December 2026: Not eligible' }),
    ).toHaveAttribute('href', `/determinations/${TOMAS_DECISION}`);
    expect(section).toHaveTextContent(
      'Rosa Prueba: QMB (Qualified Medicare Beneficiary), from December 1, 2026 through November 30, 2027',
    );
    expect(posts()).toEqual([expect.objectContaining({ url: `/api${API}/determine`, body: {} })]);
    // The list of decisions is read again, and now has them.
    const earlier = (
      await screen.findByRole('heading', { level: 2, name: 'Decisions on this application' })
    ).parentElement as HTMLElement;
    expect(within(earlier).getAllByRole('link')).toHaveLength(2);
    expect(reads().filter((url) => url.endsWith('/determinations'))).toHaveLength(2);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('decides another month when one is picked', async () => {
    const { posts } = stub({ post: () => respond(201, { ...DECIDED, granted: [] }) });
    renderApp(PATH);
    await shown('Rosa Prueba (applicant)');
    await userEvent.selectOptions(screen.getByLabelText('Decide for'), '2026-12-01');
    await decide();
    expect(
      await screen.findByText('Nobody was made eligible for more than is already on record.'),
    ).toBeInTheDocument();
    expect(posts()[0]?.body).toEqual({ month: '2026-12-01' });
  });

  it('pre-selects a renewal month from the URL, when the dropdown offers it (#45)', async () => {
    const { posts } = stub({ post: () => respond(201, { ...DECIDED, granted: [] }) });
    renderApp(`${PATH}?month=2027-11-01`);
    await shown('Rosa Prueba (applicant)');
    expect(screen.getByLabelText('Decide for')).toHaveDisplayValue('November 2027');
    await decide();
    expect(posts()[0]?.body).toEqual({ month: '2027-11-01' });
  });

  it('sends the day a renewal form was received, when one is given (#45)', async () => {
    const { posts } = stub({ post: () => respond(201, { ...DECIDED, granted: [] }) });
    renderApp(`${PATH}?month=2027-11-01`);
    await shown('Rosa Prueba (applicant)');
    await userEvent.type(
      screen.getByLabelText('Renewal form received on (optional)'),
      '2028-01-20',
    );
    await decide();
    expect(posts()[0]?.body).toEqual({ month: '2027-11-01', received_on: '2028-01-20' });
  });

  it('says why a renewal form received after today was refused', async () => {
    stub({ post: () => respond(422, { detail: [{ type: 'invalid_date' }] }) });
    renderApp(`${PATH}?month=2027-11-01`);
    await shown('Rosa Prueba (applicant)');
    await userEvent.type(
      screen.getByLabelText('Renewal form received on (optional)'),
      '2999-01-20',
    );
    await decide();
    expect(await screen.findByRole('alert')).toHaveTextContent('cannot be after today');
  });

  it('ignores a month from the URL the dropdown does not offer', async () => {
    const { posts } = stub({ post: () => respond(201, { ...DECIDED, granted: [] }) });
    renderApp(`${PATH}?month=2099-01-01`);
    await shown('Rosa Prueba (applicant)');
    await decide();
    // Not submitted as the decided month: an unoffered month never becomes the default either.
    expect(posts()[0]?.body).toEqual({});
  });

  it('lists the decisions already made, marking those made in DEMO MODE', async () => {
    stub({ past: [decisionSummary(MSP_DEMO, ROSA, '2026-11-01')] });
    renderApp(PATH);
    const link = await screen.findByRole('link', {
      name: 'Rosa Prueba, November 2026: Eligible',
    });
    expect(link.parentElement).toHaveTextContent(/^DEMO MODE/);
  });

  it.each([
    [
      'parameters_not_reviewed',
      'Someone has to review the Medicare Savings Program figures this decision needs',
    ],
    ['rules_not_in_force', 'no Medicare Savings Program rules for the date of this application'],
    ['already_being_decided', 'Someone else is deciding this application right now.'],
    ['reconsideration_over', 'within 90 days after the coverage ended'],
  ])('says why nothing was decided: %s', async (type, text) => {
    stub({ post: () => respond(409, { detail: [{ type, loc: [], msg: '' }] }) });
    renderApp(PATH);
    await shown('Rosa Prueba (applicant)');
    await decide();
    expect(await screen.findByRole('alert')).toHaveTextContent(text);
    expect(screen.getByRole('button', { name: 'Decide now' })).toBeEnabled();
  });

  it('says when the application is not found', async () => {
    stubApi({ permissions: WORKER });
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'There is no application with this number.',
    );
  });

  it('is only for staff who decide', async () => {
    stub({ permissions: ['person:read'] });
    renderApp(PATH);
    expect(await screen.findByText(/Your account cannot decide applications/)).toBeInTheDocument();
  });

  it('is fully in Spanish', async () => {
    await i18n.changeLanguage('es');
    stub();
    const { container } = renderApp(PATH);
    await shown('Rosa Prueba (solicitante)');
    expect(
      screen.getByRole('heading', {
        level: 1,
        name: 'Decidir una solicitud de los Programas de Ahorros de Medicare',
      }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText('Decidir para')).toHaveDisplayValue(
      'El mes de la solicitud (noviembre de 2026)',
    );
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe('the months that can be picked', () => {
  it('are a year either side of the month of application, without it', () => {
    const months = monthsAround('msp', '2026-11-04', '2026-11-20');
    expect(months).toHaveLength(24);
    expect(months[0]).toBe('2025-11-01');
    expect(months.at(-1)).toBe('2027-11-01');
    expect(months).not.toContain('2026-11-01');
    expect(months).toContain('2026-12-01');
  });

  it('reach a year past today, so a later renewal can be decided', () => {
    const months = monthsAround('msp', '2026-11-04', '2028-02-10');
    expect(months[0]).toBe('2025-11-01');
    expect(months.at(-1)).toBe('2029-02-01');
  });

  it('have none before a MAGI application, which asks about none', () => {
    const months = monthsAround('magi', '2026-11-04', '2026-11-20');
    expect(months).toHaveLength(12);
    expect(months[0]).toBe('2026-12-01');
  });
});
