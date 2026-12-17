/** The decision page for a Medicare Savings Program decision (#48). */
import { cleanup, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { Determination } from '../lib/determinations';
import { renderApp, respond, stubApi, WORKER } from '../test/intake';
import {
  decisionSummary,
  MSP_APPLICATION,
  MSP_APPLICATION_ID,
  MSP_APPROVED,
  MSP_DECISION,
  MSP_DEMO,
  MSP_DENIED,
  MSP_UNKNOWN,
  TOMAS,
} from '../test/msp';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';

const PATH = `/determinations/${MSP_DECISION}`;
const APPLICATION = `/v1/msp/applications/${MSP_APPLICATION_ID}`;

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

function stub(determination: Determination, person = MSP_APPLICATION.applicant, given = []) {
  return stubApi({
    permissions: WORKER,
    get: {
      [`/v1${PATH}`]: () => respond(200, determination),
      [APPLICATION]: () => respond(200, MSP_APPLICATION),
      [`${APPLICATION}/determinations`]: () =>
        respond(200, [decisionSummary(determination, person)]),
      [`/v1${PATH}/notice/given`]: () => respond(200, given),
    },
  });
}

async function show(determination: Determination, person?: string) {
  const stubbed = stub(determination, person);
  const rendered = renderApp(PATH);
  await screen.findByRole('heading', { level: 2, name: /^(How it was decided|Cómo se decidió)$/ });
  return { ...stubbed, ...rendered };
}

const under = (name: string) =>
  screen.getByRole('heading', { level: 2, name }).parentElement as HTMLElement;

describe('a Medicare Savings Program decision', () => {
  it('shows an approval: the person, the group and until when', async () => {
    const { container, reads } = await show(MSP_APPROVED);
    expect(
      screen.getByRole('heading', { level: 1, name: 'Medicare Savings Program decision' }),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(document.title).toBe(
        'Medicare Savings Program decision | RI Eligibility (open source)',
      ),
    );
    expect(under('Eligible')).toHaveTextContent(
      'Rosa Prueba can get this Medicare Savings Program for the month',
    );
    const about = under('About this decision');
    for (const text of [
      'Person decidedRosa Prueba',
      'GroupQMB (Qualified Medicare Beneficiary)',
      'Eligible throughNovember 30, 2027',
      'Groups the person qualifies forQMB (Qualified Medicare Beneficiary), SLMB (Specified Low-Income Medicare Beneficiary)',
      'Decided forDecember 2026',
    ])
      expect(about).toHaveTextContent(text);
    expect(about).not.toHaveTextContent('Groups not decided yet');
    const next = under('Next');
    expect(within(next).getByRole('link', { name: /notice/i })).toHaveAttribute(
      'href',
      `${PATH}/notice`,
    );
    expect(within(next).getByRole('link', { name: /again/i })).toHaveAttribute(
      'href',
      `/msp/applications/${MSP_APPLICATION_ID}`,
    );
    expect(reads()).toEqual([
      `/api/v1${PATH}`,
      `/api${APPLICATION}`,
      `/api${APPLICATION}/determinations`,
      `/api/v1${PATH}/notice/given`,
    ]);
    expect(screen.getByRole('main')).not.toHaveTextContent('SNAP');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('names whom the decision is about, also a spouse', async () => {
    await show(MSP_DENIED, TOMAS);
    expect(under('Not eligible')).toHaveTextContent(
      'Tomás Prueba cannot get a Medicare Savings Program for this month.',
    );
  });

  it('gives a denial its reasons in words, with the comparison', async () => {
    const { container } = await show(MSP_DENIED);
    expect(under('Why')).toHaveTextContent(
      'Countable income is over the limit ($2,100 > $1,695) [MSP-INCOME-OVER]',
    );
    expect(under('About this decision')).not.toHaveTextContent('Group');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('lists what is missing, and has no notice until it is decided', async () => {
    const { container } = await show(MSP_UNKNOWN);
    expect(under('What is missing')).toHaveTextContent('Rosa Prueba');
    expect(within(under('Next')).queryByRole('link', { name: /notice/i })).toBeNull();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('marks a decision made in DEMO MODE', async () => {
    await show(MSP_DEMO);
    expect(under('DEMO MODE Eligible')).toHaveTextContent(
      'It was made with Medicare Savings Program figures that nobody has reviewed yet.',
    );
    expect(under('DEMO MODE About this decision')).toHaveTextContent(
      'GroupSLMB (Specified Low-Income Medicare Beneficiary)',
    );
  });

  it('is fully in Spanish', async () => {
    await i18n.changeLanguage('es');
    const { container } = await show(MSP_DENIED);
    expect(
      screen.getByRole('heading', {
        level: 1,
        name: 'Decisión de los Programas de Ahorros de Medicare',
      }),
    ).toBeInTheDocument();
    expect(under('Por qué')).toHaveTextContent('Los ingresos que cuentan superan el límite');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('takes the applicant when the list does not have the decision', async () => {
    stubApi({
      permissions: WORKER,
      get: {
        [`/v1${PATH}`]: () => respond(200, MSP_APPROVED),
        [APPLICATION]: () => respond(200, MSP_APPLICATION),
        [`${APPLICATION}/determinations`]: () => respond(200, []),
        [`/v1${PATH}/notice/given`]: () => respond(500, {}),
      },
    });
    renderApp(PATH);
    expect(await screen.findByText(/Rosa Prueba can get/)).toBeInTheDocument();
    expect(under('Next')).toHaveTextContent('Not yet recorded as given.');
  });

  it('opens the notice from the decision', async () => {
    await show(MSP_APPROVED);
    await userEvent.click(screen.getByRole('link', { name: /notice/i }));
    expect(await screen.findByRole('heading', { level: 1 })).toBeInTheDocument();
  });
});
