import { cleanup, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { AppRoutes } from './App';
import i18n from './i18n';
import {
  EXPENSE_TYPES,
  INCOME_FREQUENCIES,
  INCOME_TYPES,
  INTAKE_CITIZENSHIP,
  RESOURCE_TYPES,
} from './lib/snapApplications';
import { ONE_RELATIONSHIP_KINDS } from './lib/oneApplication';
import { DECISION_ID } from './test/decisions';
import { fakeManager } from './test/fakeAuth';
import { APPLICATION_ID, renderApp, stubApi } from './test/intake';
import { axeViolations, renderWithProviders } from './test/render';

function mockFetch(ok: boolean) {
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue({
      ok,
      status: ok ? 200 : 503,
      json: () => Promise.resolve({ status: ok ? 'ok' : 'unavailable' }),
    }),
  );
}

afterEach(async () => {
  // Unmount before resetting the language so the change doesn't re-render a live tree.
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

describe('App shell', () => {
  it('shows the API as online when /healthz succeeds', async () => {
    mockFetch(true);
    renderWithProviders(<AppRoutes />);
    expect(screen.getByRole('heading', { level: 1, name: 'System status' })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Online'));
  });

  it('shows the API as unavailable when /healthz fails', async () => {
    mockFetch(false);
    renderWithProviders(<AppRoutes />);
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Unavailable'));
  });

  it('always shows the not-an-official-State-site disclaimer', async () => {
    mockFetch(true);
    renderWithProviders(<AppRoutes />);
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Online'));
    expect(screen.getByRole('contentinfo')).toHaveTextContent(
      /not an official State of Rhode Island/,
    );
  });

  it('switches language to Spanish and updates the document lang', async () => {
    mockFetch(true);
    renderWithProviders(<AppRoutes />);
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Online'));
    await userEvent.selectOptions(screen.getByLabelText('Language'), 'es');
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Estado del sistema');
    expect(document.documentElement.lang).toBe('es');
  });

  it('names the browser tab after the page, and leaves the focus alone at first', async () => {
    mockFetch(true);
    renderWithProviders(<AppRoutes />);
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Online'));
    expect(document.title).toBe('System status | RI Eligibility (open source)');
    expect(document.body).toHaveFocus();
    await userEvent.selectOptions(screen.getByLabelText('Language'), 'es');
    expect(document.title).toMatch(/^Estado del sistema \| /);
  });

  it('provides a skip link whose target is the main landmark', async () => {
    mockFetch(true);
    renderWithProviders(<AppRoutes />);
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Online'));
    const skip = screen.getByRole('link', { name: 'Skip to main content' });
    const targetId = skip.getAttribute('href')?.replace(/^#/, '') ?? '';
    expect(targetId).not.toBe('');
    expect(document.getElementById(targetId)).toBe(screen.getByRole('main'));
  });

  it('has no detectable WCAG 2.1 A/AA violations', async () => {
    mockFetch(true);
    const { container } = renderWithProviders(<AppRoutes />);
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Online'));
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe('in DEMO MODE', () => {
  const PATHS = [
    '/',
    '/account',
    '/snap/apply',
    '/snap/applications',
    `/snap/applications/${APPLICATION_ID}`,
    `/determinations/${DECISION_ID}`,
    `/determinations/${DECISION_ID}/notice`,
    `/determinations/${DECISION_ID}/answers`,
    `/snap/applications/${APPLICATION_ID}/answers`,
  ];

  it.each(PATHS)('says so at the top of %s, whoever is looking', async (path) => {
    stubApi({ demo: true });
    const { container } = renderApp(path, fakeManager());
    const banner = await screen.findByRole('complementary', { name: 'DEMO MODE' });
    expect(banner).toHaveTextContent(
      /^DEMO MODE\. This system also decides with SNAP figures that nobody has reviewed yet\./,
    );
    expect(banner.compareDocumentPosition(screen.getByRole('main'))).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says so in Spanish', async () => {
    await i18n.changeLanguage('es');
    stubApi({ demo: true });
    renderApp('/', fakeManager());
    expect(await screen.findByRole('complementary', { name: 'MODO DEMO' })).toHaveTextContent(
      'Este sistema también decide con cifras de SNAP que nadie ha revisado todavía.',
    );
  });

  it('says nothing when it is off', async () => {
    stubApi();
    renderApp('/', fakeManager());
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Online'));
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument();
    expect(document.body).not.toHaveTextContent('DEMO MODE');
  });
});

describe('locales', () => {
  it('es has every key that en has', async () => {
    const en = (await import('./i18n/locales/en.json')).default;
    const es = (await import('./i18n/locales/es.json')).default;
    const keys = (o: object, p = ''): string[] =>
      Object.entries(o).flatMap(([k, v]) =>
        typeof v === 'object' && v !== null ? keys(v, `${p}${k}.`) : [`${p}${k}`],
      );
    expect(keys(es).sort()).toEqual(keys(en).sort());
  });

  it('es uses the same placeholders as en', async () => {
    const en = (await import('./i18n/locales/en.json')).default;
    const es = (await import('./i18n/locales/es.json')).default;
    const texts = (o: object, p = ''): [string, string][] =>
      Object.entries(o).flatMap(([k, v]): [string, string][] =>
        typeof v === 'string' ? [[`${p}${k}`, v]] : texts(v as object, `${p}${k}.`),
      );
    const placeholders = (o: object) =>
      texts(o).map(([k, v]) => [k, (v.match(/{{\w+}}/g) ?? []).sort()] as const);
    expect(Object.fromEntries(placeholders(es))).toEqual(Object.fromEntries(placeholders(en)));
  });

  it.each([
    ['citizenship', INTAKE_CITIZENSHIP],
    ['relationshipKinds', ONE_RELATIONSHIP_KINDS],
    ['incomeTypes', INCOME_TYPES],
    ['expenseTypes', EXPENSE_TYPES],
    ['resourceTypes', RESOURCE_TYPES],
    ['frequencies', INCOME_FREQUENCIES],
  ] as const)('names every choice of %s', async (group, values) => {
    const en = (await import('./i18n/locales/en.json')).default;
    expect(Object.keys(en.intake[group])).toEqual([...values]);
  });
});
