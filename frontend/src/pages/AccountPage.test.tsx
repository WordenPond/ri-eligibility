import { cleanup, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import { fakeManager, fakeUser } from '../test/fakeAuth';
import { axeViolations, renderWithProviders } from '../test/render';
import { AccountPage } from './AccountPage';

const ME = {
  subject: 'user-0001',
  username: 'worker1',
  roles: ['eligibility_worker'],
  permissions: ['profile:read'],
  purposes: ['case_management', 'break_the_glass'],
};

function stubMe(ok: boolean, body: unknown = ME) {
  const fetchMock = vi.fn().mockResolvedValue({
    ok,
    status: ok ? 200 : 401,
    json: () => Promise.resolve(body),
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

afterEach(async () => {
  cleanup();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

describe('AccountPage', () => {
  it('asks a signed-out visitor to sign in and returns them here afterwards', async () => {
    const fetchMock = stubMe(true);
    const manager = fakeManager();
    renderWithProviders(<AccountPage />, { manager, path: '/account' });
    expect(await screen.findByText('Sign in to see your account.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    expect(manager.signinRedirect).toHaveBeenCalledWith('/account');
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('shows the account from /v1/me, calling it with the bearer token', async () => {
    const fetchMock = stubMe(true);
    const { container } = renderWithProviders(<AccountPage />, {
      manager: fakeManager({ user: fakeUser() }),
    });
    expect(screen.getByRole('status')).toHaveTextContent('Loading your account');
    expect(await screen.findByText('worker1')).toBeInTheDocument();
    expect(screen.getByText('Eligibility worker')).toBeInTheDocument();
    expect(screen.getByText('Case management')).toBeInTheDocument();
    expect(screen.getByText('Emergency access (reason required)')).toBeInTheDocument();
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/v1/me');
    expect(init.headers).toMatchObject({ Authorization: 'Bearer synthetic-access-token' });
    expect(await axeViolations(container)).toEqual([]);
  });

  it('shows labels in Spanish and falls back to the raw value for unknown roles', async () => {
    stubMe(true, { ...ME, username: null, roles: ['future_role'] });
    await i18n.changeLanguage('es');
    renderWithProviders(<AccountPage />, { manager: fakeManager({ user: fakeUser() }) });
    expect(await screen.findByText('future_role')).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Mi cuenta');
    expect(screen.getByText('(ninguno)')).toBeInTheDocument();
    expect(screen.getByText('Gestión de casos')).toBeInTheDocument();
  });

  it('reports an error when the API refuses', async () => {
    stubMe(false);
    renderWithProviders(<AccountPage />, { manager: fakeManager({ user: fakeUser() }) });
    await waitFor(() =>
      expect(screen.getByRole('alert')).toHaveTextContent('Your account could not be loaded.'),
    );
  });
});
