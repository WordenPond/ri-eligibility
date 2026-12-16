import { cleanup, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { SnapApplicationPage } from '../lib/snapApplications';
import { ASSISTER, renderApp, respond, stubApi, WORKER } from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';

const PATH = '/snap/applications';

silentConsole();

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const APP_1 = {
  application_id: '00000000-0000-4000-8000-000000000201',
  application_date: '2026-11-04',
  submitted_at: '2026-11-04T10:00:00Z',
  status: 'submitted' as const,
  applicant_given_name: 'Ana',
  applicant_family_name: 'Prueba',
  decided: false,
  // One day long past and one far ahead, whatever day the tests run (#159).
  decide_by: '2000-01-03' as string | null,
  deny_after: '2999-01-02' as string | null,
};
const APP_2 = {
  ...APP_1,
  application_id: '00000000-0000-4000-8000-000000000202',
  application_date: '2026-11-02',
  applicant_given_name: 'Luis',
  applicant_family_name: 'Prueba',
  decided: true,
};

const page = (applications = [APP_1, APP_2], total = applications.length): SnapApplicationPage => ({
  applications,
  page: 1,
  page_size: 25,
  total,
});

const stub = (get: Record<string, () => Promise<unknown>>, permissions = WORKER) =>
  stubApi({ permissions, get });

describe('listing SNAP applications', () => {
  it('shows the open-by-number form and a page of applications', async () => {
    const { reads } = stub({
      '/v1/snap/applications?page=1&page_size=25': () => respond(200, page()),
    });
    const { container } = renderApp(PATH);
    await screen.findByText('Ana Prueba');
    const table = screen.getByRole('table');
    const rows = within(table).getAllByRole('row');
    expect(rows).toHaveLength(3); // header + 2 applications
    const [, first, second] = rows;
    expect(within(first as HTMLElement).getByText('Ana Prueba')).toBeInTheDocument();
    expect(within(first as HTMLElement).getByText('Not yet')).toBeInTheDocument();
    expect(within(second as HTMLElement).getByText('Luis Prueba')).toBeInTheDocument();
    expect(within(second as HTMLElement).getByText('Yes')).toBeInTheDocument();
    expect(reads()).toContain('/api/v1/snap/applications?page=1&page_size=25');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('shows day 30 and day 60 of each application not decided yet, and which is past', async () => {
    const unknown = {
      ...APP_1,
      application_id: '00000000-0000-4000-8000-000000000203',
      decide_by: null,
      deny_after: null,
    };
    stub({
      '/v1/snap/applications?page=1&page_size=25': () =>
        respond(200, page([APP_1, APP_2, unknown])),
    });
    renderApp(PATH);
    await screen.findByText('Luis Prueba');
    const headers = screen.getAllByRole('columnheader').map((h) => h.textContent);
    expect(headers).toEqual(expect.arrayContaining(['Decide by (day 30)', 'Day 60']));
    const [, first, second, third] = screen.getAllByRole('row') as HTMLElement[];
    const cells = (row: HTMLElement | undefined) =>
      within(row as HTMLElement)
        .getAllByRole('cell')
        .map((c) => c.textContent);
    expect(cells(first).slice(3, 5)).toEqual(['January 3, 2000Past', 'January 2, 2999']);
    expect(cells(second).slice(3, 5)).toEqual(['', '']); // decided
    expect(cells(third).slice(3, 5)).toEqual(['', '']); // the days can't be used
  });

  it('links each row to open that application', async () => {
    stub({ '/v1/snap/applications?page=1&page_size=25': () => respond(200, page()) });
    renderApp(PATH);
    await screen.findByText('Ana Prueba');
    const link = screen.getAllByRole('link', { name: 'Open' })[0];
    expect(link).toHaveAttribute('href', `/snap/applications/${APP_1.application_id}`);
  });

  it('says when no applications match', async () => {
    stub({ '/v1/snap/applications?page=1&page_size=25': () => respond(200, page([], 0)) });
    renderApp(PATH);
    expect(await screen.findByText('No applications match.')).toBeInTheDocument();
  });

  it('filters by date and by whether it is decided', async () => {
    const { reads } = stub({
      '/v1/snap/applications?page=1&page_size=25': () => respond(200, page()),
      '/v1/snap/applications?page=1&page_size=25&filed_from=2026-11-03&decided=true': () =>
        respond(200, page([APP_2])),
    });
    renderApp(PATH);
    await screen.findByText('Ana Prueba');

    await userEvent.type(screen.getByLabelText('Filed from'), '2026-11-03');
    await userEvent.selectOptions(screen.getByLabelText('Decided'), 'Yes');
    await screen.findByText('Luis Prueba');
    expect(screen.queryByText('Ana Prueba')).not.toBeInTheDocument();
    expect(reads()).toContain(
      '/api/v1/snap/applications?page=1&page_size=25&filed_from=2026-11-03&decided=true',
    );
  });

  it('puts the oldest first, and so the nearest deadline, when asked', async () => {
    const { reads } = stub({
      '/v1/snap/applications?page=1&page_size=25': () => respond(200, page()),
      '/v1/snap/applications?page=1&page_size=25&decided=false&oldest_first=true': () =>
        respond(200, page([APP_1])),
    });
    renderApp(PATH);
    await screen.findByText('Luis Prueba');

    await userEvent.selectOptions(screen.getByLabelText('Decided'), 'Not yet');
    await userEvent.selectOptions(
      screen.getByLabelText('Order'),
      'Oldest first (nearest deadline first)',
    );
    await waitFor(() => expect(screen.queryByText('Luis Prueba')).not.toBeInTheDocument());
    expect(reads()).toContain(
      '/api/v1/snap/applications?page=1&page_size=25&decided=false&oldest_first=true',
    );
  });

  it('pages through results', async () => {
    const { reads } = stub({
      '/v1/snap/applications?page=1&page_size=25': () =>
        respond(200, { ...page([APP_1]), total: 30 }),
      '/v1/snap/applications?page=2&page_size=25': () =>
        respond(200, { ...page([APP_2]), page: 2, total: 30 }),
    });
    renderApp(PATH);
    await screen.findByText('Ana Prueba');
    expect(screen.getByText('Page 1 of 2')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Previous page' })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Next page' }));
    await screen.findByText('Luis Prueba');
    expect(screen.getByText('Page 2 of 2')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Next page' })).not.toBeInTheDocument();
    expect(reads()).toContain('/api/v1/snap/applications?page=2&page_size=25');
  });

  it('is open to assisters too, not only to workers', async () => {
    stub({ '/v1/snap/applications?page=1&page_size=25': () => respond(200, page()) }, ASSISTER);
    renderApp(PATH);
    expect(await screen.findByText('Ana Prueba')).toBeInTheDocument();
  });

  it('refuses someone without permission to read applications', async () => {
    stub({ '/v1/snap/applications?page=1&page_size=25': () => respond(200, page()) }, [
      'profile:read',
    ]);
    renderApp(PATH);
    expect(await screen.findByText('Your account cannot read applications.')).toBeInTheDocument();
  });

  it('says when the list could not be loaded', async () => {
    stub({ '/v1/snap/applications?page=1&page_size=25': () => respond(500, {}) });
    renderApp(PATH);
    expect(await screen.findByText('The applications could not be loaded.')).toBeInTheDocument();
  });
});
