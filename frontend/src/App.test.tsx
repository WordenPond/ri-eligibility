import { cleanup, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { AppRoutes } from './App';
import i18n from './i18n';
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
});
