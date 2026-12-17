/** Finding a Medicare Savings Program application (#48). */
import { cleanup, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import type { SsiApplicationPage } from '../lib/ssiApplications';
import { renderApp, respond, stubApi, WORKER } from '../test/intake';
import { MSP_APPLICATION, MSP_APPLICATION_ID, MSP_SUMMARY } from '../test/ssi';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';

const PATH = '/msp/applications';
const FIRST = '/v1/msp/applications?page=1&page_size=25';

silentConsole();

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

const OTHER = {
  ...MSP_SUMMARY,
  application_id: '00000000-0000-4000-8000-000000000302',
  application_date: '2026-10-02',
  applicant_given_name: 'Inés',
  decided: true,
};

const page = (applications = [MSP_SUMMARY, OTHER], total = applications.length, n = 1) =>
  ({ applications, page: n, page_size: 25, total }) satisfies SsiApplicationPage;

describe('listing Medicare Savings Program applications', () => {
  it('shows a page of applications, each with a link to decide it', async () => {
    const { reads } = stubApi({
      permissions: WORKER,
      get: { [FIRST]: () => respond(200, page()) },
    });
    const { container } = renderApp(PATH);
    await screen.findByText('Rosa Prueba');
    expect(
      screen.getByRole('heading', { level: 1, name: 'Medicare Savings Program applications' }),
    ).toBeInTheDocument();
    const [, first, second] = within(screen.getByRole('table')).getAllByRole('row');
    expect(first).toHaveTextContent('Rosa PruebaNovember 4, 2026Not yet');
    expect(second).toHaveTextContent('Inés PruebaOctober 2, 2026Yes');
    expect(within(first as HTMLElement).getByRole('link', { name: 'Open' })).toHaveAttribute(
      'href',
      `${PATH}/${MSP_APPLICATION_ID}`,
    );
    expect(reads()).toEqual([`/api${FIRST}`]);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('filters by the date filed and by whether it is decided', async () => {
    const { reads } = stubApi({
      permissions: WORKER,
      get: {
        [FIRST]: () => respond(200, page()),
        [`${FIRST}&decided=false`]: () => respond(200, page([MSP_SUMMARY])),
        [`${FIRST}&filed_from=2026-11-01&decided=false`]: () => respond(200, page([])),
        [`${FIRST}&filed_from=2026-11-01&filed_to=2026-11-30&decided=false`]: () =>
          respond(200, page([MSP_SUMMARY])),
      },
    });
    renderApp(PATH);
    await screen.findByText('Inés Prueba');
    await userEvent.selectOptions(screen.getByLabelText('Decided'), 'no');
    await screen.findByText('Rosa Prueba');
    expect(screen.queryByText('Inés Prueba')).toBeNull();
    await userEvent.type(screen.getByLabelText('Filed from'), '2026-11-01');
    expect(await screen.findByText('No applications match.')).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('Filed to'), '2026-11-30');
    await screen.findByText('Rosa Prueba');
    expect(reads().at(-1)).toBe(
      `/api${FIRST}&filed_from=2026-11-01&filed_to=2026-11-30&decided=false`,
    );
  });

  it('pages', async () => {
    stubApi({
      permissions: WORKER,
      get: {
        [FIRST]: () => respond(200, page([MSP_SUMMARY], 26)),
        '/v1/msp/applications?page=2&page_size=25': () => respond(200, page([OTHER], 26, 2)),
      },
    });
    renderApp(PATH);
    await screen.findByText('Page 1 of 2');
    await userEvent.click(screen.getByRole('button', { name: 'Next page' }));
    expect(await screen.findByText('Inés Prueba')).toBeInTheDocument();
    expect(screen.getByText('Page 2 of 2')).toBeInTheDocument();
  });

  it('opens an application by its number, on the MSP decide page', async () => {
    stubApi({
      permissions: WORKER,
      get: {
        [FIRST]: () => respond(200, page()),
        [`/v1/msp/applications/${MSP_APPLICATION_ID}`]: () => respond(200, MSP_APPLICATION),
        [`/v1/msp/applications/${MSP_APPLICATION_ID}/determinations`]: () => respond(200, []),
      },
    });
    renderApp(PATH);
    await userEvent.type(await screen.findByLabelText('Application number'), MSP_APPLICATION_ID);
    await userEvent.click(screen.getByRole('button', { name: 'Open' }));
    expect(
      await screen.findByRole('heading', {
        level: 1,
        name: 'Decide a Medicare Savings Program application',
      }),
    ).toBeInTheDocument();
  });

  it('says when the list cannot be loaded', async () => {
    stubApi({ permissions: WORKER, get: { [FIRST]: () => respond(500, {}) } });
    renderApp(PATH);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The applications could not be loaded.',
    );
  });

  it('is only for staff who read applications', async () => {
    stubApi({ permissions: ['profile:read'] });
    renderApp(PATH);
    expect(await screen.findByText('Your account cannot read applications.')).toBeInTheDocument();
  });

  it('is fully in Spanish', async () => {
    await i18n.changeLanguage('es');
    stubApi({ permissions: WORKER, get: { [FIRST]: () => respond(200, page()) } });
    const { container } = renderApp(PATH);
    await screen.findByText('Rosa Prueba');
    expect(
      screen.getByRole('heading', {
        level: 1,
        name: 'Solicitudes de los Programas de Ahorros de Medicare',
      }),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Programas de Ahorros de Medicare' })).toHaveAttribute(
      'href',
      PATH,
    );
    expect(await axeViolations(container)).toEqual([]);
  });
});
