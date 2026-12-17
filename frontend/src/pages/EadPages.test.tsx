/**
 * The worker's pages for Medicaid for elders and adults with disabilities (#48). They are the pages
 * of the Medicare Savings Programs (Msp*.test.tsx) with another `kind`, so what is tested here is
 * what EAD has of its own: its API, its words, its values and findings, and no Medicare questions.
 */
import { cleanup, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { Determination } from '../lib/determinations';
import type { SsiDecided } from '../lib/ssiApplications';
import { renderApp, respond, stubApi, WORKER } from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';
import {
  decisionSummary,
  EAD_APPLICATION,
  EAD_APPLICATION_ID,
  EAD_APPROVED,
  EAD_DECISION,
  EAD_DENIED,
  MSP_SUMMARY,
  ROSA,
} from '../test/ssi';

const API = `/v1/ead/applications/${EAD_APPLICATION_ID}`;
const PROGRAM = 'Medicaid for elders and adults with disabilities';

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

const definition = (term: string) =>
  screen.getByText(term, { selector: 'dt' }).nextElementSibling?.textContent;

describe('an EAD decision', () => {
  function show(determination: Determination) {
    stubApi({
      permissions: WORKER,
      get: {
        [`/v1/determinations/${EAD_DECISION}`]: () => respond(200, determination),
        [API]: () => respond(200, EAD_APPLICATION),
        [`${API}/determinations`]: () => respond(200, [decisionSummary(determination, ROSA)]),
        [`/v1/determinations/${EAD_DECISION}/notice/given`]: () => respond(200, []),
      },
    });
    const rendered = renderApp(`/determinations/${EAD_DECISION}`);
    return rendered;
  }

  it('is read from the EAD application, with its income and limit', async () => {
    const { container } = show(EAD_APPROVED);
    await screen.findByText(/can get Medicaid for elders and adults with disabilities/);
    expect(
      screen.getByRole('heading', { level: 1, name: `Decision on ${PROGRAM}` }),
    ).toBeInTheDocument();
    expect(definition('Countable income for the month')).toBe('$980');
    expect(definition('Income limit for the month')).toBe('$1,305');
    expect(definition('Eligible through')).toBe('November 30, 2027');
    // Nothing of a Medicare Savings Program.
    expect(screen.queryByText('Group', { selector: 'dt' })).toBeNull();
    expect(screen.queryByText('Months before the application', { selector: 'dt' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Decide this application again' })).toHaveAttribute(
      'href',
      `/ead/applications/${EAD_APPLICATION_ID}`,
    );
    await waitFor(() => expect(document.title).toMatch(`Decision on ${PROGRAM}`));
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says why a month before the application was denied', async () => {
    show(EAD_DENIED);
    await screen.findByText(/cannot get Medicaid for elders and adults with disabilities/);
    expect(screen.getByText(/Countable income is over the limit/)).toHaveTextContent(
      '[EAD-INCOME-OVER]',
    );
    expect(definition('Months before the application')).toBe('2');
    expect(screen.getByRole('link', { name: 'Read the notice to the person' })).toBeInTheDocument();
  });

  it('is in Spanish', async () => {
    await i18n.changeLanguage('es');
    show(EAD_DENIED);
    await screen.findByText(
      /no puede recibir Medicaid para personas mayores y adultos con discapacidades/,
    );
    expect(screen.getByText(/Los ingresos que se cuentan superan el límite/)).toBeInTheDocument();
    expect(definition('Meses antes de la solicitud')).toBe('2');
  });
});

describe('deciding an EAD application', () => {
  const DECIDED: SsiDecided = {
    determinations: [EAD_APPROVED],
    granted: [
      {
        person_id: ROSA,
        determination_id: EAD_DECISION,
        eligibility_group: 'ead',
        start: '2026-11-01',
        end: '2027-12-01',
      },
    ],
  };

  it('asks the EAD rules, and says what was granted', async () => {
    const { posts } = stubApi({
      permissions: WORKER,
      post: () => respond(201, DECIDED),
      get: {
        [API]: () => respond(200, EAD_APPLICATION),
        [`${API}/determinations`]: () => respond(200, []),
      },
    });
    const { container } = renderApp(`/ead/applications/${EAD_APPLICATION_ID}`);
    await screen.findByText(/The rules of Medicaid for elders and adults with disabilities/);
    await waitFor(() => expect(screen.queryByText(/Loading the decisions/)).toBeNull());
    expect(
      screen.getByRole('heading', { level: 1, name: `Decide an application for ${PROGRAM}` }),
    ).toBeInTheDocument();
    expect(screen.getByText(/Coverage can reach back some months/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Decide now' }));
    const done = await screen.findByRole('heading', { level: 2, name: 'Just decided' });
    expect(posts()[0]?.url).toBe(`/api${API}/determine`);
    expect(done.parentElement).toHaveTextContent(
      `Rosa Prueba: ${PROGRAM}, from November 1, 2026 through November 30, 2027`,
    );
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe('finding an EAD application', () => {
  it('is in the menu, lists EAD applications and links to the form', async () => {
    stubApi({
      permissions: WORKER,
      get: {
        '/v1/ead/applications?page=1&page_size=25': () =>
          respond(200, {
            applications: [{ ...MSP_SUMMARY, application_id: EAD_APPLICATION_ID }],
            page: 1,
            page_size: 25,
            total: 1,
          }),
      },
    });
    renderApp('/');
    await userEvent.click(await screen.findByRole('link', { name: PROGRAM }));
    expect(
      await screen.findByRole('heading', { level: 1, name: `Applications for ${PROGRAM}` }),
    ).toBeInTheDocument();
    const row = (await screen.findByText('Rosa Prueba')).closest('tr') as HTMLElement;
    expect(within(row).getByRole('link')).toHaveAttribute(
      'href',
      `/ead/applications/${EAD_APPLICATION_ID}`,
    );
    expect(screen.getByRole('link', { name: 'Enter a new application' })).toHaveAttribute(
      'href',
      '/ead/apply',
    );
  });
});

describe('entering an EAD application', () => {
  const CREATED = { application_id: EAD_APPLICATION_ID, people: [] };

  async function open() {
    const stubbed = stubApi({ permissions: WORKER, post: () => respond(201, CREATED) });
    const rendered = renderApp('/ead/apply');
    await screen.findByRole('group', { name: 'Applicant' });
    return { ...stubbed, ...rendered };
  }

  const answer = async (question: string, choice: string) =>
    userEvent.click(
      within(screen.getByRole('radiogroup', { name: question })).getByLabelText(choice),
    );
  const type = async (label: string, text: string) => {
    await userEvent.clear(screen.getByLabelText(label));
    await userEvent.type(screen.getByLabelText(label), text);
  };

  it('asks who found the person disabled or blind, and nothing about Medicare', async () => {
    const { posts, container } = await open();
    expect(
      screen.getByRole('heading', { level: 1, name: `New application for ${PROGRAM}` }),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Medicare Part A/)).toBeNull();
    expect(screen.queryByRole('group', { name: 'Extra Help' })).toBeNull();
    const findings = screen.getByRole('group', { name: 'Found blind or disabled' });
    expect(within(findings).getByLabelText('Found blind by')).toHaveDisplayValue('No finding');
    expect(await axeViolations(container)).toEqual([]);

    await type('Date of application', '2026-11-04');
    await type('First name', 'Rosa');
    await type('Last name', 'Prueba');
    await type('Date of birth', '1968-03-14');
    await userEvent.selectOptions(
      screen.getByLabelText('Citizenship or immigration status'),
      'us_citizen',
    );
    await answer('Does this person have a disability?', 'Yes');
    await userEvent.selectOptions(screen.getByLabelText('Found disabled by'), 'state_review_team');
    await answer('Does the applicant live with a husband or wife?', 'No');
    await userEvent.click(screen.getByRole('button', { name: 'Submit application' }));

    await screen.findByRole('heading', { level: 2, name: 'Application recorded' });
    expect(screen.getByRole('link', { name: 'Decide this application' })).toHaveAttribute(
      'href',
      `/ead/applications/${EAD_APPLICATION_ID}`,
    );
    const [sent] = posts();
    expect(sent?.url).toBe('/api/v1/ead/applications');
    const body = sent?.body as Record<string, unknown>;
    expect(body.people).toEqual([
      expect.objectContaining({
        given_name: 'Rosa',
        disabled: true,
        findings: [{ type: 'disabled', found_by: 'state_review_team' }],
      }),
    ]);
    expect(JSON.stringify(body)).not.toMatch(/medicare|extra_help|objected/);
  });

  it('is in Spanish', async () => {
    await i18n.changeLanguage('es');
    const { container } = await (async () => {
      stubApi({ permissions: WORKER });
      const rendered = renderApp('/ead/apply');
      await screen.findByRole('group', { name: 'Solicitante' });
      return rendered;
    })();
    expect(
      screen.getByRole('heading', {
        level: 1,
        name: 'Nueva solicitud de Medicaid para personas mayores y adultos con discapacidades',
      }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText('Discapacidad determinada por')).toHaveDisplayValue(
      'Ninguna determinación',
    );
    expect(await axeViolations(container)).toEqual([]);
  });
});
